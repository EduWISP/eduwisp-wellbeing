# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Segnalazioni alla scuola (ADR-0043, DPIA delle segnalazioni).

Il testo e le note sono cifrati a riposo (``eduwisp_users.cifratura``). Chi vede cosa lo
decidono solo le funzioni di ``regole``: qui nessuna segnalazione si legge «da sola».
"""

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from eduwisp_users.cifratura import cifra, decifra
from eduwisp_users.models import Membership, OrganizationOwned, Role

CONSERVAZIONE_GIORNI = 365  # dopo la chiusura (scelta di Michele, 28 dicembre 2026)
MAX_TESTO = 4000


class BullyingReferent(OrganizationOwned):
    """Referente per il bullismo e il cyberbullismo (L. 71/2017, art. 4)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name="docente referente",
    )

    class Meta:
        verbose_name = "referente per il bullismo"
        verbose_name_plural = "referenti per il bullismo"
        constraints = [
            models.UniqueConstraint(fields=["organization", "user"], name="referente_unico")
        ]

    def __str__(self):
        return f"{self.user} — {self.organization}"

    def clean(self):
        super().clean()
        if (
            self.user_id
            and not Membership.objects.filter(
                user_id=self.user_id,
                organization_id=self.organization_id,
                role__in=[Role.TEACHER, Role.SCHOOL_ADMIN],
            ).exists()
        ):
            raise ValidationError({"user": "Il referente deve essere un docente dell'istituto."})


class ReportKind(models.TextChoices):
    BULLISMO = "bullismo", "bullismo o cyberbullismo"
    DOCENTE = "docente", "comportamento scorretto di un docente"


class ReportAbout(models.TextChoices):
    """Chi riguarda la segnalazione: chi la fa o dei compagni (per conto di chi non osa)."""

    ME = "me", "chi segnala"
    COMPAGNI = "compagni", "uno o più compagni"


class ReportStatus(models.TextChoices):
    RICEVUTA = "ricevuta", "ricevuta"
    IN_CARICO = "in_carico", "presa in carico"
    CHIUSA = "chiusa", "chiusa"


class ReportPlace(models.TextChoices):
    SCUOLA = "scuola", "a scuola"
    ONLINE = "online", "online"
    FUORI = "fuori", "fuori dalla scuola"
    NON_DETTO = "", "non indicato"


class Report(OrganizationOwned):
    """Una segnalazione dello studente (app Studente) o di un suo genitore."""

    uid = models.UUIDField("identificativo", default=uuid.uuid4, unique=True, editable=False)
    kind = models.CharField("tipo", max_length=20, choices=ReportKind.choices)
    about = models.CharField(
        "riguarda", max_length=10, choices=ReportAbout.choices, default=ReportAbout.ME
    )
    status = models.CharField(
        "stato", max_length=20, choices=ReportStatus.choices, default=ReportStatus.RICEVUTA
    )
    student = models.ForeignKey(
        "eduwisp_school.Student",
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name="studente",
    )
    # Vuoto = ha segnalato lo studente stesso.
    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="genitore che segnala",
    )
    reported_teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="docente segnalato",
    )
    place = models.CharField(
        "dove", max_length=10, choices=ReportPlace.choices, default="", blank=True
    )
    since = models.CharField("da quando", max_length=100, blank=True)
    text_cipher = models.TextField("testo (cifrato)", blank=True)
    created_at = models.DateTimeField("inviata il", auto_now_add=True)
    taken_at = models.DateTimeField("presa in carico il", null=True, blank=True)
    closed_at = models.DateTimeField("chiusa il", null=True, blank=True)
    closed_reason = models.CharField("motivo della chiusura", max_length=300, blank=True)
    delete_after = models.DateField("da cancellare dopo il", null=True, blank=True)
    # Blocco per le autorità: finché è attivo la segnalazione non si cancella.
    legal_hold = models.CharField(
        "bloccata per le autorità (riferimento)", max_length=200, blank=True
    )
    same_organization_fields = ("student",)

    class Meta:
        verbose_name = "segnalazione"
        verbose_name_plural = "segnalazioni"
        ordering = ["-created_at"]

    def __str__(self):
        return f"Segnalazione {str(self.uid)[:8]} ({self.get_kind_display()})"

    @property
    def text(self) -> str:
        return decifra(self.text_cipher, f"report:{self.uid}") if self.text_cipher else ""

    @text.setter
    def text(self, valore: str):
        valore = (valore or "").strip()
        if len(valore) > MAX_TESTO:
            raise ValidationError({"text": f"Al massimo {MAX_TESTO} caratteri."})
        self.text_cipher = cifra(valore, f"report:{self.uid}") if valore else ""

    def clean(self):
        super().clean()
        if self.kind == ReportKind.DOCENTE and not self.reported_teacher_id:
            raise ValidationError({"reported_teacher": "Indica il docente."})
        if self.kind == ReportKind.BULLISMO and self.reported_teacher_id:
            raise ValidationError({"reported_teacher": "Solo per le segnalazioni sui docenti."})
        if (
            self.reported_teacher_id
            and not Membership.objects.filter(
                user_id=self.reported_teacher_id,
                organization_id=self.organization_id,
                role__in=[Role.TEACHER, Role.SCHOOL_ADMIN],
            ).exists()
        ):
            raise ValidationError({"reported_teacher": "Non è un docente dell'istituto."})


class ReportNote(OrganizationOwned):
    """Nota interna di chi riceve: chi segnala e i genitori non la vedono."""

    report = models.ForeignKey(
        Report, on_delete=models.CASCADE, related_name="notes", verbose_name="segnalazione"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
        verbose_name="autore",
    )
    text_cipher = models.TextField("testo (cifrato)")
    created_at = models.DateTimeField("scritta il", auto_now_add=True)
    same_organization_fields = ("report",)

    class Meta:
        verbose_name = "nota interna"
        verbose_name_plural = "note interne"
        ordering = ["created_at"]

    @property
    def text(self) -> str:
        return decifra(self.text_cipher, f"report-note:{self.report.uid}")


class SosStatus(models.TextChoices):
    ATTIVO = "attivo", "attivo"
    IN_ARRIVO = "in_arrivo", "qualcuno sta andando"
    CHIUSO = "chiuso", "chiuso"
    ANNULLATO = "annullato", "annullato dallo studente"


class SosOutcome(models.TextChoices):
    """Com'è finito un SOS: documentato all'archiviazione (scelta di Michele, 29 dicembre 2026)."""

    PERICOLO = "pericolo", "pericolo reale"
    FALSO = "falso", "falso allarme"
    INFONDATO = "infondato", "infondato"
    ERRORE = "errore", "errore dello studente"
    ALTRO = "altro", "altro"


class SosAlert(OrganizationOwned):
    """SOS lanciato dal tablet personale di uno studente (ADR-0045).

    Si conserva solo il risultato della posizione (pianta, zona, punto), mai le letture dei
    beacon. L'esito scritto da chi chiude è cifrato.
    """

    uid = models.UUIDField("identificativo", default=uuid.uuid4, unique=True, editable=False)
    student = models.ForeignKey(
        "eduwisp_school.Student",
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name="studente",
    )
    status = models.CharField(
        "stato", max_length=10, choices=SosStatus.choices, default=SosStatus.ATTIVO
    )
    plan = models.ForeignKey(
        "eduwisp_school.FloorPlan",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    zone = models.ForeignKey(
        "eduwisp_school.PlanZone",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    x = models.FloatField(null=True, blank=True)
    y = models.FloatField(null=True, blank=True)
    uncertainty_m = models.FloatField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    responder = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    responded_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    outcome_kind = models.CharField(max_length=20, choices=SosOutcome.choices, blank=True)
    # Firma di chi archivia: HMAC-SHA256 di id, esito, motivazione, autore e data.
    seal = models.CharField(max_length=64, blank=True, editable=False)
    outcome_cipher = models.TextField(blank=True, editable=False)
    delete_after = models.DateField(null=True, blank=True)
    legal_hold = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = "SOS"
        verbose_name_plural = "SOS"
        ordering = ["-created_at"]

    def __str__(self):
        return f"SOS {self.created_at:%d/%m %H:%M} ({self.get_status_display()})"

    @property
    def esito(self):
        return decifra(self.outcome_cipher, f"sos:{self.uid}") if self.outcome_cipher else ""

    @esito.setter
    def esito(self, valore):
        self.outcome_cipher = cifra(valore, f"sos:{self.uid}") if valore else ""
