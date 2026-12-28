# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""SOS a scuola (ADR-0045): chi lo riceve, dove si trova lo studente, risposta e chiusura.

La posizione si calcola una volta, dalle letture dei beacon mandate dal tablet al momento
dell'SOS; le letture non si salvano. Ogni apertura e ogni cambio finiscono nel registro.
"""

from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from eduwisp_audit.log import record
from eduwisp_audit.models import Action
from eduwisp_school.models import Guardian, PlanBeacon, StudentEnrollment
from eduwisp_school.planimetrie import dentro, stima_posizione
from eduwisp_users import push
from eduwisp_users.models import Membership, Role

from .models import CONSERVAZIONE_GIORNI, SosAlert, SosStatus

ANNULLA_SECONDI = 10
MAX_TESTO_ESITO = 1000
SCUOLA = "scuola"
FAMIGLIA = "famiglia"


def destinatari_scuola(org) -> set:
    """Docenti e dirigenza dell'istituto, account attivi."""
    return {
        m.user
        for m in Membership.objects.filter(
            organization=org, role__in=[Role.TEACHER, Role.SCHOOL_ADMIN]
        ).select_related("user")
        if m.user.is_active
    }


def familiari(student) -> set:
    return {
        g.user
        for g in Guardian.objects.filter(student=student, is_active=True).select_related("user")
        if g.user.is_active
    }


def _avvisa(sos):
    """Notifica immediata vuota a chi riceve l'SOS (ADR-0046): l'app poi chiede i dettagli."""
    push.avvisa(destinatari_scuola(sos.organization) | familiari(sos.student))


def ruolo(user, sos):
    if user is None or not user.is_authenticated:
        return None
    if user in destinatari_scuola(sos.organization):
        return SCUOLA
    if user in familiari(sos.student):
        return FAMIGLIA
    return None


def visibili_a(user, organization):
    """SOS dell'istituto che ``user`` può vedere: tutti se è docente o dirigente, altrimenti
    solo quelli dei propri figli."""
    if user is None or not user.is_authenticated or organization is None:
        return SosAlert.objects.none()
    tutti = SosAlert.objects.filter(organization=organization).exclude(status=SosStatus.ANNULLATO)
    if user in destinatari_scuola(organization):
        return tutti
    figli = Guardian.objects.filter(user=user, is_active=True, organization=organization)
    return tutti.filter(student_id__in=figli.values("student_id"))


def _posizione(org, letture):
    """(pianta, zona, x, y, incertezza) dai beacon conosciuti dell'istituto, o tutto None."""
    trovati = []
    for lettura in letture[:30]:
        q = PlanBeacon.objects.filter(
            organization=org, uuid__iexact=lettura["uuid"], major=lettura.get("major")
        ).filter(minor=lettura.get("minor"))
        b = q.select_related("plan").first()
        if b is not None:
            trovati.append((b, int(lettura["rssi"])))
    if not trovati:
        return None, None, None, None, None
    # La pianta è quella del beacon più forte; si usano solo i beacon della stessa pianta.
    pianta = max(trovati, key=lambda br: br[1])[0].plan
    stessi = [(b, r) for b, r in trovati if b.plan_id == pianta.pk]
    x, y, incertezza = stima_posizione(stessi)
    zona = next(
        (z for z in pianta.zones.all() if dentro(x, y, z.polygon)),
        None,
    )
    return pianta, zona, x, y, incertezza


@transaction.atomic
def lancia(student, letture) -> SosAlert:
    """Nuovo SOS dal tablet personale di ``student``."""
    pianta, zona, x, y, incertezza = _posizione(student.organization, letture or [])
    s = SosAlert.objects.create(
        organization=student.organization,
        student=student,
        plan=pianta,
        zone=zona,
        x=x,
        y=y,
        uncertainty_m=incertezza,
    )
    record(
        Action.SOS_CREATE,
        actor=None,
        actor_label="tablet dello studente",
        organization=student.organization,
        sos=str(s.uid),
    )
    _avvisa(s)
    return s


def annulla(student, sos, now=None):
    """Lo studente lo annulla entro [ANNULLA_SECONDI]: «era un errore»."""
    now = now or timezone.now()
    if sos.student_id != student.pk:
        raise PermissionDenied
    if sos.status != SosStatus.ATTIVO or now - sos.created_at > timedelta(seconds=ANNULLA_SECONDI):
        raise ValidationError("Non si può più annullare: qualcuno sta già arrivando.")
    sos.status = SosStatus.ANNULLATO
    sos.closed_at = now
    sos.delete_after = (now + timedelta(days=CONSERVAZIONE_GIORNI)).date()
    sos.save(update_fields=["status", "closed_at", "delete_after"])
    record(
        Action.SOS_UPDATE,
        actor=None,
        actor_label="studente",
        organization=sos.organization,
        sos=str(sos.uid),
        stato="annullato",
    )
    _avvisa(sos)


def _controlla(user, sos, vedi_come, solo_scuola=False):
    r = ruolo(user, sos)
    if r is None or (solo_scuola and r != SCUOLA):
        record(
            Action.ACCESS_DENIED,
            actor=user,
            organization=sos.organization,
            risorsa=f"sos {sos.uid}",
        )
        raise PermissionDenied
    if vedi_come:
        raise PermissionDenied("Sola lettura.")
    return r


def apri(user, sos, *, vedi_come=False) -> dict:
    r = ruolo(user, sos)
    if r is None:
        record(
            Action.ACCESS_DENIED,
            actor=user,
            organization=sos.organization,
            risorsa=f"sos {sos.uid}",
        )
        raise PermissionDenied
    record(Action.SOS_VIEW, actor=user, organization=sos.organization, sos=str(sos.uid))
    return dati(sos, r)


def dati(sos, r) -> dict:
    iscrizione = (
        StudentEnrollment.objects.filter(
            student=sos.student, school_class__school_year__is_current=True
        )
        .select_related("school_class__section")
        .first()
    )
    d = {
        "uid": str(sos.uid),
        "stato": sos.status,
        "studente": sos.student.display_name,
        "classe": str(iscrizione.school_class) if iscrizione else "",
        "il": sos.created_at.isoformat(),
        "pianta": sos.plan_id,
        "pianta_nome": f"{sos.plan.site.name} · {sos.plan.name}" if sos.plan_id else "",
        "zona": sos.zone.name if sos.zone_id else "",
        "x": sos.x,
        "y": sos.y,
        "incertezza_m": sos.uncertainty_m,
        "chi_sta_andando": str(sos.responder) if sos.responder_id else "",
        "chiuso_il": sos.closed_at.isoformat() if sos.closed_at else None,
        "puo_rispondere": r == SCUOLA and sos.status in (SosStatus.ATTIVO, SosStatus.IN_ARRIVO),
    }
    if r == SCUOLA:
        d["esito"] = sos.esito
    return d


def sto_andando(user, sos, *, vedi_come=False):
    _controlla(user, sos, vedi_come, solo_scuola=True)
    if sos.status != SosStatus.ATTIVO:
        raise ValidationError("Qualcuno sta già andando o l'SOS è chiuso.")
    sos.status = SosStatus.IN_ARRIVO
    sos.responder = user
    sos.responded_at = timezone.now()
    sos.save(update_fields=["status", "responder", "responded_at"])
    record(
        Action.SOS_UPDATE,
        actor=user,
        organization=sos.organization,
        sos=str(sos.uid),
        stato="in_arrivo",
    )
    _avvisa(sos)


def chiudi(user, sos, esito, *, vedi_come=False):
    _controlla(user, sos, vedi_come, solo_scuola=True)
    esito = str(esito or "").strip()
    if not esito:
        raise ValidationError("Scrivi in una riga com'è andata.")
    if sos.status in (SosStatus.CHIUSO, SosStatus.ANNULLATO):
        raise ValidationError("L'SOS è già chiuso.")
    now = timezone.now()
    sos.status = SosStatus.CHIUSO
    sos.closed_at = now
    sos.closed_by = user
    sos.esito = esito[:MAX_TESTO_ESITO]
    sos.delete_after = (now + timedelta(days=CONSERVAZIONE_GIORNI)).date()
    sos.save(update_fields=["status", "closed_at", "closed_by", "outcome_cipher", "delete_after"])
    record(
        Action.SOS_UPDATE,
        actor=user,
        organization=sos.organization,
        sos=str(sos.uid),
        stato="chiuso",
    )
    _avvisa(sos)


def cancella_scaduti(oggi=None) -> int:
    oggi = oggi or timezone.localdate()
    scaduti = list(
        SosAlert.objects.filter(delete_after__lt=oggi, legal_hold="").select_related("organization")
    )
    for s in scaduti:
        record(
            Action.SOS_DELETE,
            actor=None,
            actor_label="sistema",
            organization=s.organization,
            sos=str(s.uid),
        )
        s.delete()
    return len(scaduti)


def attivi(qs):
    return qs.filter(Q(status=SosStatus.ATTIVO) | Q(status=SosStatus.IN_ARRIVO))
