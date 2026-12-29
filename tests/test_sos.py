# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""SOS a scuola (ADR-0045): lancio dal tablet, zona dai beacon, chi lo vede, risposta."""

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone
from eduwisp_audit.models import AuditEvent
from eduwisp_school.models import FloorPlan, PlanBeacon, PlanZone

from eduwisp_wellbeing import sos
from eduwisp_wellbeing.models import SosAlert

from .test_api import app, tablet

T = "/api/protocol/v0/sos"
A = "/api/app/v1/sos"
PW = "x-non-usata-1"
U = "e2c56db5-dffb-48d2-b060-d0f5a71096e0"


def pianta(s):
    sede = s.classe.section.site
    p = FloorPlan.objects.create(
        organization=s.org, site=sede, name="Piano terra", width_m=40, height_m=20
    )
    bagni = PlanZone.objects.create(
        organization=s.org,
        plan=p,
        name="Bagni lato palestra",
        polygon=[[0, 0], [10, 0], [10, 10], [0, 10]],
    )
    PlanZone.objects.create(
        organization=s.org, plan=p, name="Atrio", polygon=[[10, 0], [40, 0], [40, 20], [10, 20]]
    )
    for i, (x, y) in enumerate([(3, 3), (8, 8), (30, 10)], start=1):
        PlanBeacon.objects.create(
            organization=s.org, plan=p, label=f"B{i}", uuid=U, major=1, minor=i, x=x, y=y
        )
    return p, bagni


def lancia(s, letture=None):
    return tablet(s).post(T, {"protocol_version": "0", "beacons": letture or []}, format="json")


def test_sos_con_la_zona_dai_beacon(s):
    _, bagni = pianta(s)
    r = lancia(
        s,
        [
            {"uuid": U, "major": 1, "minor": 1, "rssi": -55},
            {"uuid": U, "major": 1, "minor": 2, "rssi": -60},
            {"uuid": U, "major": 1, "minor": 3, "rssi": -90},
        ],
    )
    assert r.status_code == 201
    assert r.json()["zone"] == "Bagni lato palestra" and r.json()["undo_seconds"] == 10
    a = SosAlert.objects.get()
    assert a.zone == bagni and a.x is not None


def test_sos_senza_beacon_parte_lo_stesso(s):
    r = lancia(s)
    assert r.status_code == 201 and r.json()["zone"] is None


def test_sos_da_tablet_condiviso_rifiutato(s):
    c = tablet(s, studente=False)
    assert c.post(T, {"protocol_version": "0", "beacons": []}, format="json").status_code == 409


def test_chi_vede_l_sos(s):
    pianta(s)
    lancia(s, [{"uuid": U, "major": 1, "minor": 1, "rssi": -55}])
    uid = SosAlert.objects.get().uid
    for u in (s.docente, s.coordinatore, s.referente, s.dirigente, s.vice, s.mamma, s.papa):
        elenco = app(u).get(A).json()["attivi"]
        assert [x["uid"] for x in elenco] == [str(uid)], u
    for u in (s.it, s.altro_genitore, s.estraneo):
        assert app(u).get(A).json()["attivi"] == []
        assert app(u).get(f"{A}/{uid}").status_code == 404
    # Il genitore vede la zona ma non può rispondere né leggere l'esito.
    d = app(s.mamma).get(f"{A}/{uid}").json()
    assert d["zona"] == "Bagni lato palestra" and d["puo_rispondere"] is False and "esito" not in d
    assert app(s.mamma).post(f"{A}/{uid}/vado").status_code == 403
    zone = {z["nome"]: z["questa"] for z in app(s.docente).get(f"{A}/{uid}/pianta").json()["zone"]}
    assert zone == {"Bagni lato palestra": True, "Atrio": False}
    assert AuditEvent.objects.filter(action="sos_view").count() == 1


def test_sto_andando_e_chiusura(s):
    lancia(s)
    uid = SosAlert.objects.get().uid
    d = app(s.docente).post(f"{A}/{uid}/vado").json()
    assert d["stato"] == "in_arrivo" and d["chi_sta_andando"]
    assert app(s.coordinatore).post(f"{A}/{uid}/vado").status_code == 400
    assert (
        app(s.coordinatore).post(f"{A}/{uid}/chiudi", {"esito": ""}, format="json").status_code
        == 400
    )
    senza = app(s.coordinatore).post(f"{A}/{uid}/chiudi", {"esito": "Tutto a posto"}, format="json")
    assert senza.status_code == 403
    r = app(s.coordinatore).post(
        f"{A}/{uid}/chiudi", {"esito": "Tutto a posto", "password": PW}, format="json"
    )
    assert r.json()["stato"] == "chiuso"
    a = SosAlert.objects.get()
    assert "posto" not in a.outcome_cipher and a.esito == "Tutto a posto"
    assert app(s.docente).get(A).json()["attivi"] == []


def test_lo_studente_annulla_entro_dieci_secondi(s):
    r = lancia(s)
    uid = r.json()["id"]
    c = tablet(s)
    a = SosAlert.objects.get()
    a.created_at = timezone.now() - timedelta(seconds=30)
    a.save(update_fields=["created_at"])
    assert c.post(f"{T}/{uid}/cancel").status_code == 409
    a.created_at = timezone.now()
    a.save(update_fields=["created_at"])
    assert c.post(f"{T}/{uid}/cancel").json()["status"] == "annullato"
    assert app(s.docente).get(A).json()["attivi"] == []


def test_sos_archiviato_mai_cancellato(s):
    lancia(s)
    a = SosAlert.objects.get()
    with pytest.raises(ValidationError):
        sos.chiudi(s.docente, a, "ok", tipo="boh", password=PW)
    with pytest.raises(ValidationError):
        sos.chiudi(s.docente, a, "scherzo", tipo="falso", password=PW)
    with pytest.raises(PermissionDenied):
        sos.chiudi(
            s.docente, a, "Nessun pericolo, scherzo tra compagni.", tipo="falso", password="no"
        )
    motivo = "Nessun pericolo, scherzo tra compagni."
    sos.chiudi(s.docente, a, motivo, tipo="falso", password=PW)
    a.refresh_from_db()
    assert a.outcome_kind == "falso" and a.delete_after is None
    assert a.closed_by == s.docente and sos.sigillo_valido(a)
    a.esito = "Testo cambiato dopo"
    assert not sos.sigillo_valido(a)
    assert sos.cancella_scaduti(timezone.localdate() + timedelta(days=3650)) == 0
    assert SosAlert.objects.filter(pk=a.pk).exists()


def test_chiusura_dall_app_con_tipo(s):
    lancia(s)
    uid = SosAlert.objects.get().uid
    r = app(s.docente).post(
        f"{A}/{uid}/chiudi", {"esito": "Risolto", "tipo": "pericolo", "password": PW}, format="json"
    )
    assert r.status_code == 200 and r.json()["tipo_esito"] == "pericolo"


def test_avviso_immediato_a_chi_vede_l_sos(s, monkeypatch):
    avvisati = []
    monkeypatch.setattr(
        sos.push, "avvisa", lambda utenti: avvisati.append({u.username for u in utenti})
    )
    lancia(s)
    visti = {"docente", "coordinatore", "referente", "dirigente", "vice", "mamma", "papa"}
    assert avvisati == [visti]
    uid = SosAlert.objects.get().uid
    app(s.docente).post(f"{A}/{uid}/vado")
    assert len(avvisati) == 2 and avvisati[1] == visti


def test_azione_firmata_dal_telefono(s):
    import base64
    import json
    import time

    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from eduwisp_audit.models import Action
    from eduwisp_users import firma
    from eduwisp_users.models import AppToken, SigningKey
    from rest_framework.test import APIClient

    lancia(s)
    uid = SosAlert.objects.get().uid
    token, cred = AppToken.issue(s.docente, "telefono")
    priv = ec.generate_private_key(ec.SECP256R1())
    der = priv.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    SigningKey.objects.create(token=token, public_key=base64.b64encode(der).decode())
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION="Bearer " + cred)
    percorso = f"{A}/{uid}/vado"
    assert c.post(percorso, {}, format="json").status_code == 403  # senza firma
    corpo = json.dumps({}).encode()
    ora = int(time.time())
    sig = priv.sign(firma.testo("POST", percorso, ora, corpo), ec.ECDSA(hashes.SHA256()))
    r = c.post(
        percorso,
        corpo,
        content_type="application/json",
        HTTP_X_EDUWISP_ORA=str(ora),
        HTTP_X_EDUWISP_FIRMA=base64.b64encode(sig).decode(),
    )
    assert r.status_code == 200
    ev = AuditEvent.objects.filter(action=Action.SOS_UPDATE).latest("id")
    assert ev.details["firma"]["firmata"] is True
