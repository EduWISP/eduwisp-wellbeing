<p align="center"><img src="https://raw.githubusercontent.com/EduWISP/.github/main/branding/eduwisp-mark.svg" alt="EduWISP" height="72"></p>

# eduwisp-wellbeing

**Cyberbullismo e benessere digitale** · *Cyberbullying & digital wellbeing*

Canale di segnalazione, gestione riservata dei casi di cyberbullismo, prevenzione e benessere digitale. Non è uno strumento di sorveglianza.

> 🚧 **Stato: prima versione, solo per la demo con dati fittizi.** Regole delle segnalazioni di bullismo e sui docenti ([ADR-0043](https://eduwisp.org/docs/decisioni/0043-segnalazioni-bullismo-e-docenti/)): chi riceve, chi non vede mai, registro, cifratura e cancellazione dopo un anno. Le app e le API arrivano dopo. Prima dell'uso reale serve la [DPIA](https://eduwisp.org/docs/sicurezza-privacy/dpia-segnalazioni/) validata dall'RPD.

- `eduwisp_wellbeing.regole`: unica porta per creare, aprire e gestire una segnalazione.
- `manage.py cancella_segnalazioni_scadute`: da lanciare ogni giorno.

🇬🇧 *Reporting channel, confidential cyberbullying case management, prevention and digital wellbeing. Not a surveillance tool. **Status: first version, demo only** (ADR-0043 report rules: recipients, isolation, audit, encryption, deletion after one year). See the [design docs](https://eduwisp.org/docs/en/modules/cyberbullying/).*

## Documentazione / Documentation

- Progettazione / Design: <https://eduwisp.org/docs/moduli/cyberbullismo/>
- Mappa dei repository / Repository map: <https://eduwisp.org/docs/architettura/repository/>
- Documentazione del modulo / Module docs: [`docs/user/`](docs/user/) · [`docs/developer/`](docs/developer/)

## Dipendenze / Dependencies

[`eduwisp-utils`](https://github.com/EduWISP/eduwisp-utils), [`eduwisp-users`](https://github.com/EduWISP/eduwisp-users), [`eduwisp-audit`](https://github.com/EduWISP/eduwisp-audit), [`eduwisp-school`](https://github.com/EduWISP/eduwisp-school)

## Privacy

Dati personali previsti e regole: [PRIVACY.md](PRIVACY.md). Il rispetto della normativa su privacy e minori è un vincolo bloccante ([ADR-0008](https://eduwisp.org/docs/decisioni/0008-conformita-normativa/)).

## Responsabile del modulo / Module owner

Cerchiamo persone che vogliano prendere in carico questo modulo! Proponiti in [Discussions](https://github.com/EduWISP/docs/discussions). / *Want to own this module? Say hi in Discussions.*

## Contribuire / Contributing

Vedi [CONTRIBUTING](https://github.com/EduWISP/.github/blob/main/CONTRIBUTING.md) e il [Codice di condotta](https://github.com/EduWISP/.github/blob/main/CODE_OF_CONDUCT.md). **Mai dati personali reali** di studenti, famiglie o personale.

## Licenza / License

**AGPL-3.0-or-later**, con termini aggiuntivi di attribuzione e tutela del nome (sezione 7): vedi [LICENSE](LICENSE) e [NOTICE.md](NOTICE.md). Chi usa o modifica EduWISP deve sempre indicare «Basato su EduWISP» e non può usare il nome e il logo per versioni modificate. Licenza scelta secondo le [linee guida AgID](https://eduwisp.org/docs/decisioni/0006-licenza/) per il software usato via rete.

*AGPL-3.0-or-later with additional attribution and trademark terms (section 7): see LICENSE and NOTICE.md.*

I contributi richiedono il [DCO](https://github.com/EduWISP/.github/blob/main/CONTRIBUTING.md#dco) (`git commit -s`).
