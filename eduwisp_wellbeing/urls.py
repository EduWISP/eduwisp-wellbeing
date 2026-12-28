# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Da includere nel progetto: path("", include("eduwisp_wellbeing.urls"))."""

from django.urls import path

from . import api

app_name = "eduwisp_wellbeing"

P = "api/app/v1/"
urlpatterns = [
    path("api/protocol/v0/reports/teachers", api.DocentiTablet.as_view(), name="tablet_docenti"),
    path("api/protocol/v0/reports", api.SegnalazioneTablet.as_view(), name="tablet_segnala"),
    path(P + "segnalazioni", api.Segnalazioni.as_view(), name="segnalazioni"),
    path(P + "segnalazioni/<uuid:uid>", api.Segnalazione.as_view(), name="segnalazione"),
    path(
        P + "segnalazioni/<uuid:uid>/<slug:azione>",
        api.Azione.as_view(),
        name="segnalazione_azione",
    ),
    path(P + "figli/<int:pk>/docenti", api.DocentiFiglio.as_view(), name="docenti_figlio"),
    # SOS (ADR-0045)
    path("api/protocol/v0/sos", api.SosTablet.as_view(), name="sos_tablet"),
    path(
        "api/protocol/v0/sos/<uuid:uid>/cancel", api.SosAnnullaTablet.as_view(), name="sos_annulla"
    ),
    path(P + "sos", api.ElencoSos.as_view(), name="sos"),
    path(P + "sos/<uuid:uid>", api.DettaglioSos.as_view(), name="sos_dettaglio"),
    path(P + "sos/<uuid:uid>/pianta", api.PiantaSos.as_view(), name="sos_pianta"),
    path(P + "sos/<uuid:uid>/<slug:azione>", api.AzioneSos.as_view(), name="sos_azione"),
]
