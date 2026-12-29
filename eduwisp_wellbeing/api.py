# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""API delle segnalazioni (ADR-0043).

- Protocollo v0, dal tablet dello studente: elenco dei docenti della classe e invio.
- App v1, per chi riceve e per i genitori: elenco, dettaglio, invio, presa in carico,
  chiusura e note. Le regole su chi vede cosa stanno tutte in ``regole``.
"""

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from eduwisp_apps.policy import studente_del_dispositivo
from eduwisp_audit.log import con_firma
from eduwisp_devices.api.views import ProtocolView, error
from eduwisp_protocol import PROTOCOL_VERSION
from eduwisp_school.models import (
    Guardian,
    StudentEnrollment,
    TeachingAssignment,
)
from eduwisp_users import firma
from eduwisp_users.apiauth import BaseApp
from eduwisp_users.contesto import contesto_base
from rest_framework.response import Response

from . import regole, sos
from .models import Report, ReportKind, SosAlert


def docenti_della_classe(student):
    """Docenti della classe attuale dello studente: solo id e nome."""
    iscrizione = (
        StudentEnrollment.objects.filter(
            student=student, school_class__school_year__is_current=True
        )
        .select_related("school_class")
        .first()
    )
    if iscrizione is None:
        return []
    classe = iscrizione.school_class
    utenti = {
        a.teacher
        # Un incarico su tutta la sezione vale per ogni sua classe (come in eduwisp_school).
        for a in TeachingAssignment.objects.filter(
            organization=student.organization, school_year=classe.school_year
        )
        .filter(Q(school_class=classe) | Q(school_class__isnull=True, section=classe.section_id))
        .select_related("teacher")
    }
    return sorted(
        ({"id": u.pk, "name": u.get_full_name() or u.get_username()} for u in utenti),
        key=lambda d: d["name"],
    )


def _docente(student, pk):
    if pk is None:
        return None
    for d in docenti_della_classe(student):
        if d["id"] == pk:
            return get_user_model().objects.get(pk=pk)
    raise ValidationError("Il docente non insegna nella classe.")


# Protocollo v0 (tablet dello studente) ---------------------------------------------------


class _DalTablet(ProtocolView):
    def studente(self, request):
        device, err = self.authenticated_device(request)
        if err:
            return None, err
        s = studente_del_dispositivo(device)
        if s is None:
            return None, error(
                "not_personal_device", "Le segnalazioni partono solo dai tablet personali.", 409
            )
        return s, None


class DocentiTablet(_DalTablet):
    def get(self, request):
        s, err = self.studente(request)
        if err:
            return err
        return Response({"protocol_version": PROTOCOL_VERSION, "teachers": docenti_della_classe(s)})


class SegnalazioneTablet(_DalTablet):
    def post(self, request):
        s, err = self.studente(request)
        if err:
            return err
        data = self.validated("report", request.data)
        try:
            r = regole.crea_da_studente(
                s,
                data["kind"],
                testo=data.get("text", ""),
                dove=data.get("place", ""),
                da_quando=data.get("since", ""),
                docente=_docente(s, data.get("teacher")),
                riguarda=data.get("about", "me"),
            )
        except ValidationError as e:
            return error("invalid_request", " ".join(e.messages), 400)
        return Response({"protocol_version": PROTOCOL_VERSION, "id": str(r.uid)}, status=201)


# App v1 (personale e genitori) -----------------------------------------------------------


def _breve(report, user):
    r = regole.ruolo(user, report)
    d = {
        "uid": str(report.uid),
        "tipo": report.kind,
        "stato": report.status,
        "inviata_il": report.created_at.isoformat(),
    }
    if r == regole.RICEVENTE:
        d["studente"] = report.student.display_name
    return d


def _trova(ctx, uid):
    try:
        return regole.visibili_a(ctx.user, ctx.organization).get(uid=uid)
    except (Report.DoesNotExist, ValidationError, ValueError):
        raise Http404 from None


def _json(d):
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in d.items()}


class Segnalazioni(BaseApp):
    def get(self, request):
        ctx = contesto_base(request)
        if ctx.vedi_come or ctx.organization is None:
            return Response([])
        elenco = regole.visibili_a(ctx.user, ctx.organization).select_related("student")
        return Response([_breve(r, ctx.user) for r in elenco[:200]])

    def post(self, request):
        """Un genitore segnala per il proprio figlio."""
        ctx = contesto_base(request)
        g = Guardian.objects.filter(
            user=ctx.user,
            student_id=request.data.get("figlio"),
            is_active=True,
            organization=ctx.organization,
        ).first()
        if g is None:
            raise Http404
        tipo = request.data.get("tipo")
        if tipo not in ReportKind.values:
            raise ValidationError("Tipo di segnalazione non valido.")
        pk = request.data.get("docente")
        r = regole.crea_da_genitore(
            ctx.user,
            g.student,
            tipo,
            testo=str(request.data.get("testo", "")),
            dove=str(request.data.get("dove", "")),
            da_quando=str(request.data.get("da_quando", "")),
            docente=_docente(g.student, int(pk)) if pk else None,
        )
        return Response({"uid": str(r.uid)}, status=201)


class DocentiFiglio(BaseApp):
    def get(self, request, pk):
        ctx = contesto_base(request)
        g = Guardian.objects.filter(
            user=ctx.user, student_id=pk, is_active=True, organization=ctx.organization
        ).first()
        if g is None:
            raise Http404
        return Response(docenti_della_classe(g.student))


class Segnalazione(BaseApp):
    def get(self, request, uid):
        ctx = contesto_base(request)
        r = _trova(ctx, uid)
        dati = regole.apri(ctx.user, r, vedi_come=ctx.vedi_come)
        dati["note"] = [_json(n) for n in dati.get("note", [])] if "note" in dati else None
        if dati["note"] is None:
            del dati["note"]
        return Response(_json(dati))


class _Firmata(BaseApp):
    """Azione del personale: firmata dal telefono (ADR-0047), con la firma nel registro."""

    def post(self, request, *args, **kwargs):
        dati = firma.verifica(request)
        with con_firma(dati):
            return self.azione(request, *args, **kwargs)


class Azione(_Firmata):
    def azione(self, request, uid, azione):
        ctx = contesto_base(request)
        r = _trova(ctx, uid)
        if azione == "prendi":
            regole.prendi_in_carico(ctx.user, r, vedi_come=ctx.vedi_come)
        elif azione == "chiudi":
            regole.chiudi(ctx.user, r, str(request.data.get("motivo", "")), vedi_come=ctx.vedi_come)
        elif azione == "nota":
            regole.aggiungi_nota(
                ctx.user, r, str(request.data.get("testo", "")), vedi_come=ctx.vedi_come
            )
        else:
            raise Http404
        return Response({"stato": r.status, "il": timezone.now().isoformat()})


# SOS (ADR-0045) ---------------------------------------------------------------------------


class SosTablet(_DalTablet):
    def post(self, request):
        s, err = self.studente(request)
        if err:
            return err
        data = self.validated("sos", request.data)
        nuovo = sos.lancia(s, data.get("beacons", []))
        return Response(
            {
                "protocol_version": PROTOCOL_VERSION,
                "id": str(nuovo.uid),
                "zone": nuovo.zone.name if nuovo.zone_id else None,
                "undo_seconds": sos.ANNULLA_SECONDI,
            },
            status=201,
        )


class SosAnnullaTablet(_DalTablet):
    def post(self, request, uid):
        s, err = self.studente(request)
        if err:
            return err
        alert = SosAlert.objects.filter(uid=uid, student=s).first()
        if alert is None:
            return error("not_found", "SOS non trovato.", 404)
        try:
            sos.annulla(s, alert)
        except ValidationError as e:
            return error("too_late", e.messages[0], 409)
        return Response({"protocol_version": PROTOCOL_VERSION, "status": alert.status})


def _sos(ctx, uid):
    try:
        return sos.visibili_a(ctx.user, ctx.organization).get(uid=uid)
    except (SosAlert.DoesNotExist, ValidationError, ValueError):
        raise Http404 from None


class ElencoSos(BaseApp):
    """SOS attivi (in cima a tutto nelle app) e gli ultimi chiusi."""

    def get(self, request):
        ctx = contesto_base(request)
        if ctx.vedi_come or ctx.organization is None:
            return Response({"attivi": [], "recenti": []})
        qs = sos.visibili_a(ctx.user, ctx.organization).select_related(
            "student", "zone", "plan__site", "responder"
        )
        attivi = [sos.dati(a, sos.ruolo(ctx.user, a)) for a in sos.attivi(qs)[:20]]
        recenti = [
            {
                "uid": str(a.uid),
                "studente": a.student.display_name,
                "il": a.created_at.isoformat(),
                "stato": a.status,
            }
            for a in qs.exclude(uid__in=[x["uid"] for x in attivi])[:20]
        ]
        return Response({"attivi": attivi, "recenti": recenti})


class DettaglioSos(BaseApp):
    def get(self, request, uid):
        ctx = contesto_base(request)
        return Response(sos.apri(ctx.user, _sos(ctx, uid), vedi_come=ctx.vedi_come))


class AzioneSos(_Firmata):
    def azione(self, request, uid, azione):
        ctx = contesto_base(request)
        a = _sos(ctx, uid)
        if azione == "vado":
            sos.sto_andando(ctx.user, a, vedi_come=ctx.vedi_come)
        elif azione == "chiudi":
            sos.chiudi(
                ctx.user,
                a,
                request.data.get("esito", ""),
                tipo=request.data.get("tipo") or "altro",
                password=request.data.get("password"),
                vedi_come=ctx.vedi_come,
            )
        else:
            raise Http404
        return Response(sos.dati(a, sos.ruolo(ctx.user, a)))


class PiantaSos(BaseApp):
    """Disegno della pianta di un SOS visibile all'utente, con le zone: per mostrare il punto."""

    def get(self, request, uid):
        ctx = contesto_base(request)
        a = _sos(ctx, uid)
        if a.plan_id is None:
            raise Http404
        p = a.plan
        return Response(
            {
                "nome": f"{p.site.name} · {p.name}",
                "larghezza_m": float(p.width_m),
                "altezza_m": float(p.height_m),
                "zone": [
                    {"nome": z.name, "poligono": z.polygon, "questa": z.pk == a.zone_id}
                    for z in p.zones.all()
                ],
                "x": a.x,
                "y": a.y,
                "incertezza_m": a.uncertainty_m,
            }
        )
