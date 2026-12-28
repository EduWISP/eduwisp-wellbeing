# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""API delle segnalazioni: dal tablet dello studente e dalle app (ADR-0043)."""

import pytest
from eduwisp_devices.models import Device, DeviceAssignment
from eduwisp_users.models import AppToken
from rest_framework.test import APIClient

from eduwisp_wellbeing.models import Report

T = "/api/protocol/v0/reports"
A = "/api/app/v1/segnalazioni"


def tablet(s, studente=True):
    d = Device(organization=s.org, platform="android", agent_version="1", os_version="15")
    token = d.issue_token()
    d.save()
    DeviceAssignment.objects.create(
        organization=s.org,
        device=d,
        school_class=s.classe,
        student=s.studente if studente else None,
    )
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION="Bearer " + token)
    return c


def app(user):
    _, cred = AppToken.issue(user, "Telefono di prova")
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION="Bearer " + cred)
    return c


def segnala(c, **kw):
    return c.post(T, {"protocol_version": "0", **kw}, format="json")


def test_docenti_della_classe_dal_tablet(s):
    r = tablet(s).get(T + "/teachers")
    assert r.status_code == 200
    assert {d["id"] for d in r.json()["teachers"]} == {s.coordinatore.pk, s.docente.pk}


def test_studente_segnala_bullismo(s):
    r = segnala(tablet(s), kind="bullismo", text="Mi prendono in giro.", place="scuola")
    assert r.status_code == 201
    rep = Report.objects.get(uid=r.json()["id"])
    assert rep.student == s.studente and rep.text == "Mi prendono in giro."


def test_studente_segnala_docente_della_classe(s):
    r = segnala(tablet(s), kind="docente", text="Urla sempre.", teacher=s.docente.pk)
    assert r.status_code == 201
    assert Report.objects.get(uid=r.json()["id"]).about == "me"


def test_studente_segnala_per_i_compagni(s):
    r = segnala(
        tablet(s),
        kind="docente",
        text="Umilia due compagni.",
        teacher=s.docente.pk,
        about="compagni",
    )
    assert r.status_code == 201
    assert Report.objects.get(uid=r.json()["id"]).about == "compagni"
    assert segnala(tablet(s), kind="bullismo", text="x", about="tutti").status_code == 400


def test_docente_fuori_classe_rifiutato(s):
    r = segnala(tablet(s), kind="docente", text="x", teacher=s.referente.pk)
    assert r.status_code == 400


def test_tablet_condiviso_rifiutato(s):
    assert segnala(tablet(s, studente=False), kind="bullismo").status_code == 409


def test_campo_sconosciuto_rifiutato(s):
    assert segnala(tablet(s), kind="bullismo", posizione="1,2").status_code == 400


def test_senza_credenziale(s):
    assert APIClient().post(T, {}, format="json").status_code == 401


@pytest.fixture
def rep(s):
    uid = segnala(tablet(s), kind="docente", text="Urla.", teacher=s.docente.pk).json()["id"]
    return uid


def test_elenco_e_dettaglio_per_chi_riceve(s, rep):
    c = app(s.dirigente)
    assert [x["uid"] for x in c.get(A).json()] == [rep]
    d = c.get(f"{A}/{rep}").json()
    assert d["testo"] == "Urla." and d["studente"] == "Studente Fittizio"


def test_docente_segnalato_non_vede(s, rep):
    c = app(s.docente)
    assert c.get(A).json() == []
    assert c.get(f"{A}/{rep}").status_code == 404


def test_genitore_vede_senza_note(s, rep):
    app(s.dirigente).post(f"{A}/{rep}/nota", {"testo": "Parlato col docente."}, format="json")
    d = app(s.mamma).get(f"{A}/{rep}").json()
    assert d["testo"] == "Urla." and "note" not in d and "studente" not in d


def test_altro_genitore_e_it_non_vedono(s, rep):
    for u in (s.altro_genitore, s.it, s.estraneo):
        assert app(u).get(f"{A}/{rep}").status_code == 404


def test_presa_in_carico_e_chiusura(s, rep):
    c = app(s.coordinatore)
    assert c.post(f"{A}/{rep}/prendi").json()["stato"] == "in_carico"
    assert c.post(f"{A}/{rep}/chiudi", {"motivo": ""}, format="json").status_code == 400
    assert c.post(f"{A}/{rep}/chiudi", {"motivo": "Risolto."}, format="json").status_code == 200
    assert Report.objects.get(uid=rep).delete_after is not None


def test_genitore_non_puo_prendere_in_carico(s, rep):
    assert app(s.mamma).post(f"{A}/{rep}/prendi").status_code == 403


def test_genitore_segnala_per_il_figlio(s):
    c = app(s.mamma)
    assert {d["id"] for d in c.get(f"/api/app/v1/figli/{s.studente.pk}/docenti").json()} == {
        s.coordinatore.pk,
        s.docente.pk,
    }
    r = c.post(A, {"figlio": s.studente.pk, "tipo": "bullismo", "testo": "Lo isolano."})
    assert r.status_code == 201


def test_genitore_non_segnala_per_altri(s):
    r = app(s.altro_genitore).post(A, {"figlio": s.studente.pk, "tipo": "bullismo"})
    assert r.status_code == 404


def test_docenti_con_incarico_su_tutta_la_sezione(s):
    from django.contrib.auth import get_user_model
    from eduwisp_school.models import TeachingAssignment

    from eduwisp_wellbeing.api import docenti_della_classe

    u = get_user_model().objects.create_user("sezione", first_name="Docente", last_name="Sezione")
    TeachingAssignment.objects.create(
        organization=s.org,
        teacher=u,
        school_year=s.classe.school_year,
        section=s.classe.section,
        subject="Storia",
    )
    assert u.pk in [d["id"] for d in docenti_della_classe(s.studente)]
