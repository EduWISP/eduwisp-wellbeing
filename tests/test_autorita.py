# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
import json
import os
from datetime import date

import pytest
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from eduwisp_audit.models import Action, AuditEvent

from eduwisp_wellbeing import autorita, regole
from eduwisp_wellbeing.models import Report, ReportKind

pytestmark = pytest.mark.django_db


def test_estrazione_completa_e_registrata(s):
    r = regole.crea_da_studente(
        s.studente, ReportKind.BULLISMO, testo="Mi spingono.", riguarda="me"
    )
    regole.aggiungi_nota(s.coordinatore, r, "Parlato con la classe.")
    testo, impronta, avvisati = autorita.estrai(
        richiesta="Prot. 123/2026", operatore="Mario Rossi", segnalazioni=[str(r.uid)]
    )
    dati = json.loads(testo)
    assert dati["segnalazioni"][0]["testo"] == "Mi spingono."
    assert dati["segnalazioni"][0]["note_interne"][0]["testo"] == "Parlato con la classe."
    ev = AuditEvent.objects.get(action=Action.AUTHORITY_EXPORT)
    assert ev.reason == "Prot. 123/2026" and impronta in json.dumps(ev.details)
    assert "Mi spingono" not in json.dumps(ev.details)
    # Email a dirigente e vicepresidi, senza il contenuto.
    assert avvisati and len(mail.outbox) == 1
    assert "Prot. 123/2026" in mail.outbox[0].body and "Mi spingono" not in mail.outbox[0].body


def test_richiesta_obbligatoria_e_id_sconosciuti(s):
    r = regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="x")
    with pytest.raises(ValidationError):
        autorita.estrai(richiesta="", operatore="Mario", segnalazioni=[str(r.uid)])
    with pytest.raises(ValidationError):
        autorita.estrai(
            richiesta="P", operatore="Mario", segnalazioni=["00000000-0000-0000-0000-000000000000"]
        )


def test_blocco_ferma_la_cancellazione_fino_allo_sblocco(s):
    r = regole.crea_da_studente(s.studente, ReportKind.DOCENTE, testo="x", docente=s.docente)
    regole.chiudi(s.coordinatore, r, "fatto")
    autorita.estrai(richiesta="Prot. 9", operatore="Mario", studente=s.studente.pk)
    Report.objects.filter(pk=r.pk).update(delete_after=date(2027, 1, 1))
    assert regole.cancella_scadute(oggi=date(2028, 1, 1)) == 0
    assert autorita.sblocca(richiesta="Prot. 9", operatore="Mario") == 1
    assert regole.cancella_scadute(oggi=date(2028, 1, 1)) == 1


def test_comando_scrive_file_solo_per_root(s, tmp_path):
    r = regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="x")
    f = tmp_path / "estrazione.json"
    call_command(
        "estrai_per_autorita",
        richiesta="Prot. 1",
        operatore="Mario",
        segnalazione=[str(r.uid)],
        uscita=str(f),
    )
    assert oct(os.stat(f).st_mode & 0o777) == "0o600"
    with pytest.raises(CommandError):
        call_command(
            "estrai_per_autorita",
            richiesta="Prot. 1",
            operatore="Mario",
            segnalazione=[str(r.uid)],
            uscita=str(f),
        )
