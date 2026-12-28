# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
import os

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from eduwisp_wellbeing.autorita import estrai, sblocca


class Command(BaseCommand):
    help = (
        "Estrae segnalazioni e SOS per le autorità, su richiesta scritta. Il file resta "
        "leggibile solo da root; l'estrazione va nel registro e blocca la cancellazione."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--richiesta", required=True, help="riferimento della richiesta (es. protocollo)"
        )
        parser.add_argument("--operatore", required=True, help="nome e cognome di chi estrae")
        parser.add_argument(
            "--segnalazione", action="append", default=[], help="id della segnalazione"
        )
        parser.add_argument("--sos", action="append", default=[], help="id dell'SOS")
        parser.add_argument(
            "--studente", type=int, help="tutte le segnalazioni e gli SOS di uno studente"
        )
        parser.add_argument("--uscita", help="file JSON da scrivere (permessi 0600)")
        parser.add_argument(
            "--sblocca", action="store_true", help="toglie il blocco della richiesta"
        )

    def handle(self, *args, **o):
        try:
            if o["sblocca"]:
                n = sblocca(richiesta=o["richiesta"], operatore=o["operatore"])
                self.stdout.write(f"Blocco tolto da {n} elementi.")
                return
            if not o["uscita"]:
                raise CommandError("Indica il file con --uscita.")
            try:
                fd = os.open(o["uscita"], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError as e:
                raise CommandError("Il file esiste già: scegli un altro nome.") from e
            try:
                testo, impronta, avvisati = estrai(
                    richiesta=o["richiesta"],
                    operatore=o["operatore"],
                    segnalazioni=o["segnalazione"],
                    sos=o["sos"],
                    studente=o["studente"],
                )
            except BaseException:
                os.close(fd)
                os.unlink(o["uscita"])
                raise
        except ValidationError as e:
            raise CommandError(" ".join(e.messages)) from e
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(testo)
        self.stdout.write(f"Scritto {o['uscita']}\nSHA-256: {impronta}")
        if avvisati:
            self.stdout.write(f"Avvisati via email: {', '.join(avvisati)}")
        else:
            self.stderr.write("ATTENZIONE: nessuna email della dirigenza, avvisala di persona.")
