# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Chi riceve, chi vede e chi agisce su una segnalazione (ADR-0043).

Ogni lettura o modifica passa da qui. Le pagine e le API **non** filtrano da sole: usano
``visibili_a``, ``apri`` e le azioni sotto, che controllano i permessi e scrivono il
registro (eduwisp-audit).

Regole:

- bullismo: referente per il bullismo, coordinatore della classe, dirigente e vicepresidi;
- docente: dirigente e vicepresidi, coordinatore della classe;
- il **docente segnalato** non è mai tra i destinatari, qualunque ruolo abbia;
- i **genitori** attivi dello studente sono sempre informati e vedono la segnalazione come
  chi l'ha fatta (testo e stato, non le note interne), anche se lo studente è maggiorenne;
- l'amministratore di sistema non vede nulla se non ha un ruolo tra i destinatari;
- il «vedi come» non apre mai una segnalazione.
"""

from datetime import date, timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from eduwisp_audit.log import record
from eduwisp_audit.models import Action
from eduwisp_school.models import (
    LEVEL_YEARS,
    AssignmentKind,
    Guardian,
    SchoolLevel,
    StudentEnrollment,
    TeachingAssignment,
)
from eduwisp_users import push
from eduwisp_users.cifratura import cifra
from eduwisp_users.models import Membership, Role

from .models import (
    CONSERVAZIONE_GIORNI,
    BullyingReferent,
    Report,
    ReportKind,
    ReportNote,
    ReportStatus,
)

RICEVENTE = "ricevente"
FAMIGLIA = "famiglia"


def _classe_attuale(student):
    iscrizione = (
        StudentEnrollment.objects.filter(
            student=student, school_class__school_year__is_current=True
        )
        .select_related("school_class")
        .first()
    )
    return iscrizione.school_class if iscrizione else None


#: Anni di scuola dopo l'ordine attuale, fino alla quinta superiore.
ANNI_DOPO = {SchoolLevel.PRIMARIA: 8, SchoolLevel.SECONDARIA_1: 5, SchoolLevel.SECONDARIA_2: 0}


def fine_percorso(student):
    """Fine prevista della quinta superiore (31 agosto), dalla classe attuale o dall'età."""
    classe = _classe_attuale(student)
    if classe is not None:
        livello = classe.section.site.level
        if livello in ANNI_DOPO:
            resta = LEVEL_YEARS[livello] - classe.year_number + ANNI_DOPO[livello]
            fine = classe.school_year.end_date
            return date(fine.year + max(resta, 0), 8, 31)
    if student.birth_date:
        # Di regola la quinta superiore finisce l'estate in cui si compiono 19 anni.
        return date(student.birth_date.year + 19, 8, 31)
    return None


def scadenza(report, adesso):
    """Bullismo e cyberbullismo restano fino alla fine del percorso scolastico (scelta di
    Michele, 29 dicembre 2026); le altre segnalazioni un anno dopo la chiusura."""
    minimo = (adesso + timedelta(days=CONSERVAZIONE_GIORNI)).date()
    if report.kind != ReportKind.BULLISMO:
        return minimo
    fine = fine_percorso(report.student)
    return max(minimo, fine) if fine else minimo


def _coordinatori(student):
    classe = _classe_attuale(student)
    if classe is None:
        return set()
    incarichi = TeachingAssignment.objects.filter(
        organization=student.organization,
        kind=AssignmentKind.COORDINATORE,
        school_year=classe.school_year,
    ).filter(Q(school_class=classe) | Q(school_class__isnull=True, section=classe.section_id))
    return {i.teacher for i in incarichi.select_related("teacher")}


def _dirigenza(org):
    return {
        m.user
        for m in Membership.objects.filter(organization=org, role=Role.SCHOOL_ADMIN).select_related(
            "user"
        )
        if m.user.is_active
    }


def dirigente_segnalato(report) -> bool:
    """Vero se il docente segnalato è un dirigente (non vicepreside): l'app indica anche
    l'Ufficio scolastico regionale."""
    if not report.reported_teacher_id:
        return False
    return Membership.objects.filter(
        user_id=report.reported_teacher_id,
        organization_id=report.organization_id,
        role=Role.SCHOOL_ADMIN,
        is_deputy=False,
    ).exists()


def destinatari(report) -> set:
    """Persone della scuola che ricevono la segnalazione."""
    persone = _dirigenza(report.organization) | _coordinatori(report.student)
    if report.kind == ReportKind.BULLISMO:
        persone |= {
            r.user
            for r in BullyingReferent.objects.filter(organization=report.organization)
            .select_related("user")
            .filter(user__is_active=True)
        }
    return {p for p in persone if p.pk != report.reported_teacher_id}


def familiari(report) -> set:
    """Genitori o tutori con accesso attivo: sempre informati."""
    return {
        g.user
        for g in Guardian.objects.filter(student=report.student, is_active=True).select_related(
            "user"
        )
        if g.user.is_active
    }


def ruolo(user, report):
    """``RICEVENTE``, ``FAMIGLIA`` o ``None``."""
    if user is None or not user.is_authenticated or user.pk == report.reported_teacher_id:
        return None
    if user in destinatari(report):
        return RICEVENTE
    if user in familiari(report):
        return FAMIGLIA
    return None


def visibili_a(user, organization):
    """Segnalazioni dell'istituto che ``user`` può vedere (senza registrare aperture)."""
    if user is None or not user.is_authenticated:
        return Report.objects.none()
    tutte = Report.objects.filter(organization=organization).exclude(reported_teacher=user)
    ammesse = [r.pk for r in tutte.select_related("student") if ruolo(user, r) is not None]
    return Report.objects.filter(pk__in=ammesse)


def _controlla(user, report, vedi_come, ammessi):
    if vedi_come:
        raise PermissionDenied("Il «vedi come» non apre le segnalazioni.")
    r = ruolo(user, report)
    if r not in ammessi:
        record(
            Action.ACCESS_DENIED,
            actor=user if user is not None and user.is_authenticated else None,
            actor_label=None if user is not None and user.is_authenticated else "anonimo",
            organization=report.organization,
            report=str(report.uid),
        )
        raise PermissionDenied("Non puoi vedere questa segnalazione.")
    return r


def apri(user, report, *, vedi_come=False) -> dict:
    """Contenuto della segnalazione per ``user``; registra l'apertura."""
    r = _controlla(user, report, vedi_come, {RICEVENTE, FAMIGLIA})
    record(Action.REPORT_VIEW, actor=user, organization=report.organization, report=str(report.uid))
    dati = {
        "uid": str(report.uid),
        "tipo": report.kind,
        "riguarda": report.about,
        "stato": report.status,
        "dove": report.place,
        "da_quando": report.since,
        "testo": report.text,
        "inviata_il": report.created_at,
        "chiusa_il": report.closed_at,
        "motivo_chiusura": report.closed_reason,
        "da_genitore": report.reported_by_id is not None,
    }
    if r == RICEVENTE:
        dati["studente"] = report.student.display_name
        dati["docente_segnalato"] = (
            str(report.reported_teacher) if report.reported_teacher_id else ""
        )
        dati["anche_ufficio_scolastico"] = dirigente_segnalato(report)
        dati["note"] = [
            {"autore": str(n.author) if n.author_id else "", "testo": n.text, "il": n.created_at}
            for n in report.notes.select_related("author")
        ]
    return dati


def _nuova(org, kind, student, testo, dove, da_quando, docente, genitore, etichetta, riguarda="me"):
    with transaction.atomic():
        report = Report(
            organization=org,
            kind=kind,
            about=riguarda or "me",
            student=student,
            reported_by=genitore,
            reported_teacher=docente,
            place=dove or "",
            since=(da_quando or "")[:100],
        )
        report.text = testo
        report.full_clean()
        report.save()
        record(
            Action.REPORT_CREATE,
            actor=genitore,
            actor_label=etichetta,
            organization=org,
            report=str(report.uid),
            tipo=kind,
        )
        # Notifica immediata vuota (ADR-0046); mai al docente segnalato.
        push.avvisa(
            {
                p
                for p in destinatari(report) | familiari(report)
                if p.pk != report.reported_teacher_id
            }
        )
    return report


def crea_da_studente(
    student, kind, *, testo="", dove="", da_quando="", docente=None, riguarda="me"
):
    """Segnalazione inviata dall'app Studente del tablet di ``student``: per sé o per compagni."""
    return _nuova(
        student.organization,
        kind,
        student,
        testo,
        dove,
        da_quando,
        docente,
        None,
        "studente",
        riguarda,
    )


def crea_da_genitore(user, student, kind, *, testo="", dove="", da_quando="", docente=None):
    """Segnalazione di un genitore (app Genitore o portale) per il proprio figlio."""
    if not Guardian.objects.filter(
        user=user, student=student, is_active=True, organization=student.organization
    ).exists():
        raise PermissionDenied("Puoi segnalare solo per i tuoi figli.")
    return _nuova(student.organization, kind, student, testo, dove, da_quando, docente, user, None)


def prendi_in_carico(user, report, *, vedi_come=False):
    _controlla(user, report, vedi_come, {RICEVENTE})
    if report.status != ReportStatus.RICEVUTA:
        raise ValidationError("La segnalazione è già presa in carico o chiusa.")
    report.status = ReportStatus.IN_CARICO
    report.taken_at = timezone.now()
    report.save(update_fields=["status", "taken_at"])
    record(
        Action.REPORT_UPDATE,
        actor=user,
        organization=report.organization,
        report=str(report.uid),
        stato=report.status,
    )


def chiudi(user, report, motivo, *, vedi_come=False):
    _controlla(user, report, vedi_come, {RICEVENTE})
    motivo = (motivo or "").strip()
    if not motivo:
        raise ValidationError("Scrivi il motivo della chiusura.")
    if report.status == ReportStatus.CHIUSA:
        raise ValidationError("La segnalazione è già chiusa.")
    adesso = timezone.now()
    report.status = ReportStatus.CHIUSA
    report.closed_at = adesso
    report.closed_reason = motivo[:300]
    report.delete_after = scadenza(report, adesso)
    report.save(update_fields=["status", "closed_at", "closed_reason", "delete_after"])
    record(
        Action.REPORT_UPDATE,
        actor=user,
        organization=report.organization,
        report=str(report.uid),
        stato=report.status,
    )


def aggiungi_nota(user, report, testo, *, vedi_come=False):
    _controlla(user, report, vedi_come, {RICEVENTE})
    testo = (testo or "").strip()
    if not testo:
        raise ValidationError("La nota è vuota.")
    nota = ReportNote.objects.create(
        organization=report.organization,
        report=report,
        author=user,
        text_cipher=cifra(testo[:4000], f"report-note:{report.uid}"),
    )
    record(
        Action.REPORT_UPDATE,
        actor=user,
        organization=report.organization,
        report=str(report.uid),
        nota=True,
    )
    return nota


def cancella_scadute(oggi=None) -> int:
    """Cancella le segnalazioni chiuse da più del periodo di conservazione."""
    oggi = oggi or timezone.localdate()
    scadute = []
    for r in Report.objects.filter(delete_after__lt=oggi, legal_hold="").select_related(
        "organization", "student"
    ):
        # Uno studente bocciato o ancora iscritto: il bullismo resta fino alla nuova fine prevista.
        if r.kind == ReportKind.BULLISMO and _classe_attuale(r.student) is not None:
            fine = fine_percorso(r.student)
            if fine and fine >= oggi:
                r.delete_after = fine
                r.save(update_fields=["delete_after"])
                continue
        scadute.append(r)
    for r in scadute:
        record(
            Action.REPORT_DELETE,
            actor=None,
            actor_label="sistema",
            organization=r.organization,
            report=str(r.uid),
        )
        r.delete()
    return len(scadute)
