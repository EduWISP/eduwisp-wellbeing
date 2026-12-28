# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Estrazione di segnalazioni e SOS per le autorità (scelta di Michele, 29 dicembre 2026).

La fa l'amministratore IT dalla riga di comando del server, solo su richiesta scritta di
un'autorità o del dirigente: serve il riferimento della richiesta. Ogni estrazione resta nel
registro (eduwisp-audit) e blocca la cancellazione automatica di quanto estratto.
"""

import hashlib
import json
import logging

from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from eduwisp_audit.log import record
from eduwisp_audit.models import Action

from .models import Report, ReportNote, SosAlert
from .regole import _dirigenza
from .sos import sigillo_valido

log = logging.getLogger(__name__)


def _data(d):
    return d.isoformat() if d else None


def _persona(u):
    return u.get_full_name() or u.get_username() if u else None


def _segnalazione(r):
    return {
        "id": str(r.uid),
        "tipo": r.kind,
        "riguarda": r.about,
        "stato": r.status,
        "studente": str(r.student),
        "studente_id": r.student_id,
        "segnalata_da": _persona(r.reported_by) or "studente",
        "docente_segnalato": _persona(r.reported_teacher),
        "dove": r.place,
        "da_quando": r.since,
        "testo": r.text,
        "inviata_il": _data(r.created_at),
        "presa_in_carico_il": _data(r.taken_at),
        "chiusa_il": _data(r.closed_at),
        "motivo_chiusura": r.closed_reason,
        "note_interne": [
            {"autore": _persona(n.author), "il": _data(n.created_at), "testo": n.text}
            for n in ReportNote.objects.filter(report=r).order_by("created_at")
        ],
    }


def _sos(s):
    return {
        "id": str(s.uid),
        "stato": s.status,
        "studente": str(s.student),
        "studente_id": s.student_id,
        "lanciato_il": _data(s.created_at),
        "pianta": str(s.plan) if s.plan_id else None,
        "zona": str(s.zone) if s.zone_id else None,
        "punto": [s.x, s.y] if s.x is not None else None,
        "incertezza_m": s.uncertainty_m,
        "risponde": _persona(s.responder),
        "risposto_il": _data(s.responded_at),
        "chiuso_il": _data(s.closed_at),
        "chiuso_da": _persona(s.closed_by),
        "tipo_esito": s.outcome_kind,
        "esito": s.esito,
        "firma": s.seal,
        "firma_valida": sigillo_valido(s) if s.seal else None,
    }


def estrai(*, richiesta, operatore, segnalazioni=(), sos=(), studente=None):
    """Restituisce (testo JSON, impronta SHA-256) e blocca la cancellazione di quanto estratto."""
    richiesta = (richiesta or "").strip()[:200]
    operatore = (operatore or "").strip()[:150]
    if not richiesta or not operatore:
        raise ValidationError("Servono il riferimento della richiesta e il nome di chi estrae.")
    rs = Report.objects.filter(uid__in=list(segnalazioni))
    ss = SosAlert.objects.filter(uid__in=list(sos))
    if studente is not None:
        rs = rs | Report.objects.filter(student_id=studente)
        ss = ss | SosAlert.objects.filter(student_id=studente)
    rs, ss = list(rs.distinct()), list(ss.distinct())
    trovati = {str(o.uid) for o in rs + ss}
    mancano = {str(u) for u in (*segnalazioni, *sos)} - trovati
    if mancano or not trovati:
        raise ValidationError("Segnalazioni o SOS non trovati.")
    adesso = timezone.now()
    dati = {
        "estrazione": {
            "richiesta": richiesta,
            "operatore": operatore,
            "il": adesso.isoformat(),
            "nota": "Dati personali di minori: da consegnare solo all'autorità richiedente.",
        },
        "segnalazioni": [_segnalazione(r) for r in rs],
        "sos": [_sos(s) for s in ss],
    }
    testo = json.dumps(dati, ensure_ascii=False, indent=2, default=str)
    impronta = hashlib.sha256(testo.encode()).hexdigest()
    with transaction.atomic():
        for o in rs + ss:
            o.legal_hold = richiesta
            o.save(update_fields=["legal_hold"])
            record(
                Action.LEGAL_HOLD,
                actor=None,
                actor_label=f"amministratore IT: {operatore}",
                organization=o.organization,
                reason=richiesta,
                oggetto=str(o.uid),
                blocco=True,
            )
        orgs = {o.organization for o in rs + ss}
        for org in orgs:
            record(
                Action.AUTHORITY_EXPORT,
                actor=None,
                actor_label=f"amministratore IT: {operatore}",
                organization=org,
                reason=richiesta,
                segnalazioni=[str(r.uid) for r in rs if r.organization == org],
                sos=[str(s.uid) for s in ss if s.organization == org],
                sha256=impronta,
            )
    avvisati = []
    for org in orgs:
        avvisati += avvisa_dirigenza(org, richiesta, operatore, len(rs), len(ss), impronta)
    return testo, impronta, avvisati


def avvisa_dirigenza(org, richiesta, operatore, n_segnalazioni, n_sos, impronta):
    """Email a dirigente e vicepresidi: solo il fatto, mai il contenuto estratto."""
    indirizzi = sorted({u.email for u in _dirigenza(org) if u.email})
    if not indirizzi:
        log.warning("Estrazione per le autorità senza email della dirigenza (istituto %s)", org.pk)
        return []
    send_mail(
        "EduWISP: estrazione di dati per le autorità",
        f"Nell'istituto {org} l'amministratore IT {operatore} ha estratto dati per le autorità.\n\n"
        f"Riferimento della richiesta: {richiesta}\n"
        f"Segnalazioni estratte: {n_segnalazioni}\n"
        f"SOS estratti: {n_sos}\n"
        f"Impronta SHA-256 del file: {impronta}\n\n"
        "Quanto estratto non verrà cancellato finché il blocco non viene tolto. "
        "L'operazione è nel registro degli accessi. Se non ne siete a conoscenza, "
        "verificate subito con l'amministratore IT.\n",
        None,
        indirizzi,
        fail_silently=False,
    )
    return indirizzi


def sblocca(*, richiesta, operatore):
    """Toglie il blocco legato a una richiesta: la cancellazione automatica riprende."""
    n = 0
    for modello in (Report, SosAlert):
        for o in modello.objects.filter(legal_hold=richiesta):
            o.legal_hold = ""
            o.save(update_fields=["legal_hold"])
            record(
                Action.LEGAL_HOLD,
                actor=None,
                actor_label=f"amministratore IT: {operatore}",
                organization=o.organization,
                reason=richiesta,
                oggetto=str(o.uid),
                blocco=False,
            )
            n += 1
    return n
