# Checklist di revisione di un'architettura

Riporta solo i punti che falliscono, ordinati per rischio, ognuno con la correzione.

| Area | Domanda | Fallisce se |
|---|---|---|
| Idempotenza | Ogni passo si può ripetere senza effetti doppi? | C'è un insert senza chiave naturale, un file sovrascritto, un contatore incrementato a ogni tentativo |
| Determinismo | Stessa chiave, stesso risultato? | Si usa `now()`, caso senza seme, modello o prompt non versionati |
| Stato | Una sola fonte di verità per lo stato della run? | Lo stato sta in più posti o si deduce dai log |
| Errori | Temporanei e definitivi sono distinti? | Si ritenta un dato sbagliato o si fallisce su un 503 |
| Deadline | Il lavoro p99 sta sotto la deadline con margine? | p99 vicino alla deadline della coda o del servizio |
| Contropressione | Chi limita la velocità verso le fonti e il database? | Il limite sta nel codice o non c'è |
| Punti caldi | C'è un documento, una riga o un oggetto scritto da tutti? | Sì |
| Recupero | Cosa succede a una run appesa o fallita? | Nessun lock con scadenza, nessun flusso di recupero, nessun alert |
| Dati | Strati, contratto, provenienza, conservazione sono scritti? | Un campo cambia significato, manca la fonte, la conservazione è "per sempre" per default |
| Sicurezza | Account per ruolo, permessi sulla risorsa, nessuna chiave JSON, secret in Secret Manager? | Ruoli a livello di progetto, chiavi nel repo o nei log |
| Osservabilità | Log strutturati con chiave della run, metriche, alert su fallimento, durata, run mancante? | Un fallimento si scopre da un utente |
| Costi | Costo fisso a riposo, costo per run, tetto e budget? | Servizio con costo fisso non motivato, chiamate a modelli senza tetto |
| Modelli | Porta, schema d'uscita, cache, tetto, valutazione? | Prompt sparsi, parsing a mano, nessun set d'oro |
| IaC | Tutto in Terraform, piano letto prima dell'apply? | Risorse fatte a mano |
| Reversibilità | Come si torna indietro? | Migrazione senza rollback, decisione senza ADR |
