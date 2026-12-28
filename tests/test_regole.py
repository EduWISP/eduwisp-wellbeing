# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Isolamento delle segnalazioni: chi riceve, chi non vede mai, registro e conservazione."""

from datetime import date, timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone
from eduwisp_audit.models import Action, AuditEvent
from eduwisp_school.models import StudentEnrollment
from eduwisp_users.models import Membership

from eduwisp_wellbeing import regole
from eduwisp_wellbeing.models import Report, ReportKind, ReportStatus


def nomi(utenti):
    return {u.username for u in utenti}


def test_bullismo_va_a_referente_coordinatore_e_dirigenza(s):
    r = regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="mi prendono in giro")
    assert nomi(regole.destinatari(r)) == {"referente", "coordinatore", "dirigente", "vice"}
    assert nomi(regole.familiari(r)) == {"mamma", "papa"}


def test_docente_segnalato_non_vede_mai(s):
    r = regole.crea_da_studente(s.studente, ReportKind.DOCENTE, testo="urla", docente=s.docente)
    assert nomi(regole.destinatari(r)) == {"coordinatore", "dirigente", "vice"}
    with pytest.raises(PermissionDenied):
        regole.apri(s.docente, r)
    assert not regole.visibili_a(s.docente, s.org).exists()


def test_coordinatore_segnalato_escluso(s):
    r = regole.crea_da_genitore(
        s.mamma, s.studente, ReportKind.DOCENTE, testo="x", docente=s.coordinatore
    )
    assert "coordinatore" not in nomi(regole.destinatari(r))
    with pytest.raises(PermissionDenied):
        regole.apri(s.coordinatore, r)


def test_dirigente_segnalato_va_ai_vicepresidi_e_ufficio_scolastico(s):
    r = regole.crea_da_studente(s.studente, ReportKind.DOCENTE, testo="x", docente=s.dirigente)
    assert nomi(regole.destinatari(r)) == {"coordinatore", "vice"}
    assert regole.apri(s.vice, r)["anche_ufficio_scolastico"] is True


def test_chi_non_e_coinvolto_non_vede(s):
    r = regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="segreto")
    for u in (s.docente, s.it, s.altro_genitore, s.estraneo, s.superuser):
        with pytest.raises(PermissionDenied):
            regole.apri(u, r)
        assert not regole.visibili_a(u, s.org).exists()


def test_vedi_come_non_apre(s):
    r = regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="x")
    with pytest.raises(PermissionDenied):
        regole.apri(s.dirigente, r, vedi_come=True)
    with pytest.raises(PermissionDenied):
        regole.chiudi(s.dirigente, r, "motivo", vedi_come=True)


def test_famiglia_vede_testo_e_stato_ma_non_le_note(s):
    r = regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="in bagno")
    regole.aggiungi_nota(s.referente, r, "parlato con la classe")
    dati = regole.apri(s.papa, r)
    assert dati["testo"] == "in bagno"
    assert "note" not in dati and "studente" not in dati
    assert regole.apri(s.referente, r)["note"][0]["testo"] == "parlato con la classe"
    with pytest.raises(PermissionDenied):
        regole.aggiungi_nota(s.papa, r, "x")


def test_genitore_segnala_solo_per_i_propri_figli(s):
    with pytest.raises(PermissionDenied):
        regole.crea_da_genitore(s.altro_genitore, s.studente, ReportKind.BULLISMO, testo="x")


def test_testo_cifrato_a_riposo(s):
    r = regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="parola-unica-123")
    grezzo = Report.objects.values_list("text_cipher", flat=True).get(pk=r.pk)
    assert "parola-unica-123" not in grezzo and grezzo.startswith("v1:")


def test_registro_senza_contenuti(s):
    r = regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="contenuto-delicato")
    regole.apri(s.referente, r)
    eventi = AuditEvent.objects.filter(details__report=str(r.uid))
    assert set(eventi.values_list("action", flat=True)) == {
        Action.REPORT_CREATE,
        Action.REPORT_VIEW,
    }
    assert all("contenuto-delicato" not in str(e.details) for e in eventi)


def test_accesso_negato_registrato(s):
    r = regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="x")
    with pytest.raises(PermissionDenied):
        regole.apri(s.docente, r)
    assert AuditEvent.objects.filter(action=Action.ACCESS_DENIED, actor=s.docente).exists()


def test_stati_e_cancellazione_dopo_un_anno(s):
    r = regole.crea_da_studente(s.studente, ReportKind.DOCENTE, testo="x", docente=s.docente)
    regole.prendi_in_carico(s.coordinatore, r)
    with pytest.raises(ValidationError):
        regole.chiudi(s.coordinatore, r, "")
    regole.chiudi(s.coordinatore, r, "risolto con la classe")
    r.refresh_from_db()
    assert r.status == ReportStatus.CHIUSA
    assert r.delete_after == (r.closed_at + timedelta(days=365)).date()
    assert regole.cancella_scadute(oggi=r.delete_after) == 0
    assert regole.cancella_scadute(oggi=r.delete_after + timedelta(days=1)) == 1
    assert not Report.objects.filter(pk=r.pk).exists()
    assert AuditEvent.objects.filter(action=Action.REPORT_DELETE).exists()


def test_regole_di_validita(s):
    with pytest.raises(ValidationError):
        regole.crea_da_studente(s.studente, ReportKind.DOCENTE, testo="manca il docente")
    with pytest.raises(ValidationError):
        regole.crea_da_studente(s.studente, ReportKind.DOCENTE, docente=s.mamma)
    with pytest.raises(ValidationError):
        regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="x" * 4001)


def test_genitore_disattivato_non_vede(s):
    r = regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="x")
    from eduwisp_school.models import Guardian

    Guardian.objects.filter(user=s.papa).update(is_active=False)
    with pytest.raises(PermissionDenied):
        regole.apri(s.papa, r)


def test_referente_deve_essere_docente(s):
    from eduwisp_wellbeing.models import BullyingReferent

    ref = BullyingReferent(organization=s.org, user=s.mamma)
    with pytest.raises(ValidationError):
        ref.full_clean()
    assert Membership.objects.filter(user=s.mamma).exists()
    assert timezone.now()


def test_avviso_immediato_mai_al_docente_segnalato(s, monkeypatch):
    avvisati = []
    monkeypatch.setattr(regole.push, "avvisa", lambda utenti: avvisati.append(nomi(utenti)))
    regole.crea_da_studente(s.studente, ReportKind.DOCENTE, testo="urla", docente=s.docente)
    assert avvisati == [{"coordinatore", "dirigente", "vice", "mamma", "papa"}]


def test_bullismo_resta_fino_alla_fine_della_quinta_superiore(s):
    # Seconda media, anno che finisce il 31 agosto 2027: ancora 1 anno di medie e 5 di superiori.
    r = regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="x")
    regole.chiudi(s.coordinatore, r, "risolto")
    r.refresh_from_db()
    assert r.delete_after == date(2033, 8, 31)
    assert regole.cancella_scadute(oggi=date(2033, 8, 31)) == 0
    assert regole.cancella_scadute(oggi=date(2033, 9, 1)) == 1


def test_bullismo_senza_classe_conta_dall_eta(s):
    StudentEnrollment.objects.filter(student=s.studente).delete()
    s.studente.birth_date = date(2015, 3, 1)
    s.studente.save()
    r = regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="x")
    regole.chiudi(s.dirigente, r, "risolto")
    r.refresh_from_db()
    assert r.delete_after == date(2034, 8, 31)


def test_bullismo_di_chi_e_ancora_iscritto_non_si_cancella(s):
    r = regole.crea_da_studente(s.studente, ReportKind.BULLISMO, testo="x")
    regole.chiudi(s.coordinatore, r, "risolto")
    # Data già passata ma lo studente è ancora iscritto (per esempio bocciato): si rinvia.
    Report.objects.filter(pk=r.pk).update(delete_after=date(2027, 1, 1))
    assert regole.cancella_scadute(oggi=date(2027, 6, 1)) == 0
    r.refresh_from_db()
    assert r.delete_after == date(2033, 8, 31)
