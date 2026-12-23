# ADR · Una run `prezzi` fallita senza messaggio: il log va reso leggibile

- **Stato:** proposto dal curator

## In breve

Il 2026-12-22 una run `prezzi` è fallita una volta, e il registro dei problemi non ha raccolto nessun messaggio. Dal log non si capisce il motivo. Nel codice, una delle tre righe che scrivono `run.failed` non riporta i campi `error` ed `error_type`: un fallimento passato da lì arriva senza messaggio. Proposta: aggiungere quei due campi a quella riga. Si cambia una riga e non serve toccare Terraform.

## Contesto

- **Problema:** `prezzi: run.failed`, impronta `4892b41efd8e`.
- **Volte:** 1, dal 2026-12-22 12:00 al 2026-12-22 12:00 UTC (alle 13:00 ora italiana, dentro l'orario del flusso, 9–18 dal lunedì al venerdì secondo `docs/flussi.md`).
- **Run di esempio:** `prezzi@2026-12-22T12:00:00+00:00`.
- **Messaggi:** nessuno.

In `src/etl/runs/service.py` l'evento `run.failed` si scrive in tre punti:

1. **`_run` (riga 253):** la raccolta o il lancio del caricamento che segue va in errore. Riporta `error` ed `error_type`.
2. **`recover` (riga 146):** una run rimasta appesa dopo che il lucchetto è scaduto. Riporta `error` ed `error_type` (`Interrotta`).
3. **`launch` (riga 117):** l'accodamento su Cloud Tasks non riesce. Qui c'è solo `logger.exception("Accodamento fallito", ...)` con `event: run.failed`, **senza `error` né `error_type`**. Il motivo finisce in Firestore (`ledger.fail`) e nello stack trace, ma non nei campi che leggono la dashboard e il curator. Per la dashboard `error_type` è la colonna «causa».

Il punto 3 spiega bene il «nessun messaggio», ma non lo prova. Può darsi che il messaggio ci sia e che sia la query del curator a non leggerlo. Con una sola volta non si parla di un problema che si ripete. Il guaio è che, se si ripete, oggi non si saprebbe perché.

## Opzioni

**A. Aggiungere `error` ed `error_type` alla riga 117.** Si aggiungono `"error": str(exc), "error_type": type(exc).__name__`, come già fanno gli altri due punti.
- Costo: una riga, più un test che controlli i campi nel log dell'accodamento fallito.
- Rischio: molto basso. Il nome dell'evento non cambia, quindi `monitoring.tf`, le query in `infra/terraform/sql/` e il runbook restano come sono.

**B. Come A, più un controllo della query del curator.** Si verifica che il curator legga `jsonPayload.error` e, quando manca, ripieghi su `error_type` o sul testo dello stack trace.
- Costo: A più una piccola modifica nel repository del curator (`Bynca/bynca-controllo`).
- Rischio: basso, ma tocca un altro repository e un'altra PR.

**C. Non fare niente e guardare a mano.** Si cerca il motivo nel documento Firestore `runs/prezzi@2026-12-22T12:00:00+00:00`, nel campo dell'errore, e si chiude.
- Costo: nessuno nel codice.
- Rischio: la prossima volta che un accodamento fallisce, il problema arriva di nuovo senza messaggio.

## Proposta

Opzione **A** subito, in una PR piccola dentro questo repository. Prima di aprirla, si legge il documento Firestore della run di esempio per confermare che il motivo era davvero un accodamento fallito. Se invece l'errore viene da `_run` o da `recover`, il campo `error` era già presente e va fatta l'opzione **B**. L'opzione C si fa comunque come primo passo, perché costa pochi minuti.

## Come si torna indietro

Si annulla la PR con `git revert`. I due campi aggiunti sono solo in più: nessun allarme, metrica o query dipende dalla loro assenza, quindi toglierli riporta tutto com'era prima senza effetti collaterali.
