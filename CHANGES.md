# Changelog — eduwisp-wellbeing

## Non rilasciato / Unreleased

- Azioni del personale su segnalazioni e SOS firmate dal telefono (ADR-0047); la firma finisce nel registro. / *Staff actions signed by the phone.*

- Estrazione per le autorità: comando `estrai_per_autorita` per l'amministratore IT (riferimento della richiesta obbligatorio, file 0600, impronta SHA-256), registrata nel registro, con blocco della cancellazione (`--sblocca` per toglierlo) ed email a dirigente e vicepresidi senza il contenuto. / *Authority export with legal hold and notice to the head teacher.*
- SOS: non si cancellano più, si archiviano. Chi archivia sceglie l'esito (pericolo reale, falso allarme, infondato, errore, altro), spiega il perché (almeno 20 caratteri per falso e infondato) e firma confermando la propria password; il server sigilla l'archiviazione (HMAC-SHA256) e ogni modifica successiva si riconosce. / *SOS alerts are archived with a signed, documented outcome.*

- Segnalazioni: campo «riguarda» (chi segnala, oppure uno o più compagni che non hanno il coraggio di farlo), dal tablet (`about`) e nel dettaglio per chi la riceve. / *Reports record whether they concern the reporter or classmates.*

- Le segnalazioni di bullismo e cyberbullismo restano fino alla fine prevista della quinta superiore dello studente (dalla classe attuale o, senza classe, dall'età), mai meno di un anno dopo la chiusura; se lo studente è ancora iscritto la cancellazione si rinvia. Le altre segnalazioni restano un anno. / *Bullying reports are kept until the end of the student's upper secondary school.*

- Notifica immediata vuota (ADR-0046) quando parte, si annulla, è preso in carico o si chiude un SOS, e a ogni nuova segnalazione (mai al docente segnalato). / *Immediate empty notification on SOS and new reports.*

- SOS a scuola (ADR-0045, proposta): `POST /api/protocol/v0/sos` dal tablet personale con le letture dei beacon, zona calcolata sulla pianta, annullabile entro 10 secondi; per le app `GET /api/app/v1/sos` (attivi e recenti), dettaglio, pianta, «vado» e «chiudi». Lo vedono docenti, dirigenza e genitori dello studente; esito cifrato, cancellazione un anno dopo.

- Corretto: l'elenco dei docenti della classe ignorava gli incarichi su tutta la sezione, che in eduwisp-school valgono per ogni classe della sezione.

- API delle segnalazioni: dal tablet dello studente (protocollo v0, docenti della classe e invio) e dalle app (elenco, dettaglio, segnalazione del genitore, presa in carico, chiusura, note). 15 test in più.

- Prima versione delle segnalazioni (ADR-0043): modelli, regole su destinatari e isolamento, registro, testo cifrato, cancellazione dopo un anno; 15 test. Solo per la demo, DPIA da validare. / *First version of reports (ADR-0043), demo only.*
- Creazione del repository (fase di progettazione). / *Repository created (design phase).*
- Licenza AGPL-3.0-or-later con termini aggiuntivi (sezione 7), publiccode.yml e controllo DCO. / *AGPL-3.0-or-later licence with additional terms, publiccode.yml and DCO check.*
