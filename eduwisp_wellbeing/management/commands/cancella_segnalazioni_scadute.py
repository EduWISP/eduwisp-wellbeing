# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
from django.core.management.base import BaseCommand

from eduwisp_wellbeing.regole import cancella_scadute
from eduwisp_wellbeing.sos import cancella_scaduti


class Command(BaseCommand):
    help = "Cancella le segnalazioni chiuse da più di un anno (ADR-0043). Da lanciare ogni giorno."

    def handle(self, *args, **options):
        self.stdout.write(f"Segnalazioni cancellate: {cancella_scadute()}")
        self.stdout.write(f"SOS cancellati: {cancella_scaduti()}")
