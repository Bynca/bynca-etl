# Architettura

[← README](../README.md)

```mermaid
flowchart LR
  S[Cloud Scheduler<br/>*/15 Europe/Rome] -- "POST /runs (OIDC)" --> A[Cloud Run egm-mini-etl-api]
  A -- "register: queued" --> F[(Firestore runs/run_key)]
  A -- "crea task" --> Q[Cloud Tasks etl-main<br/>1 task alla volta]
  Q -- "POST /tasks/main (OIDC)" --> A
  A -- "claim, extract → transform → load, esito" --> F
```

| Passo | Cosa succede |
|---|---|
| `POST /runs` | Calcola `run_key = flusso@slot`, con lo slot in UTC arrotondato al minuto. Lo slot viene dall'header `X-CloudScheduler-ScheduleTime` oppure da `slot` nel corpo. Se l'header è nel futuro (lancio manuale dello Scheduler, che manda l'orario della prossima esecuzione) lo slot è l'ora attuale e nel log c'è l'evento `run.manual` (#28). Registra la run come `queued` e crea un task, solo se la run non è già in coda, in corso o chiusa |
| Cloud Tasks `etl-main` | Consegna **un task alla volta** (`max_concurrent_dispatches = 1`). Se la risposta è `500`, ritenta fino a 3 volte |
| `POST /tasks/main` | Se la run aspetta da più di `MAX_WAIT` (15 minuti) diventa `skipped`. Altrimenti prende il lucchetto (25 minuti) ed esegue extract → transform → load. Chiude la run come `completed` oppure `failed` |
| `force: true` | Rilancia una run `completed`, `skipped` o `failed` con la stessa `run_key`, sempre passando dalla coda. Nel registro resta `forced = true` |

**Stati di una run:** `queued` → `running` → `completed`, `failed` oppure `skipped`.

**Esiti di `/tasks`:**

| Esito | Codice HTTP | Quando |
|---|---|---|
| `completed` | 200 | La run è finita bene |
| `skipped` | 200 | La run ha aspettato troppo |
| `duplicate` | 200 | La run è già in corso con lucchetto valido, oppure è già chiusa |
| `failed` | 500 | Errore: Cloud Tasks ritenta |

**Archivio dei file:** il programma salva PDF, Markdown e JSON nella cartella `FILES_DIR`, come file normali. In locale è `./data/files`; su GCP la stessa cartella è il bucket `<PROJECT_ID>-files`, quindi i file restano anche quando l'istanza si spegne. Come organizzarli non è ancora deciso (#22, #41). Tre limiti, perché sotto c'è un bucket:
- due scritture insieme sullo stesso file: vince l'ultima, senza avviso;
- non ci va un database SQLite;
- i file temporanei vanno in `/tmp`.

**Idempotenza della load:** è logica di business ed è decisa in ADR 0005 (#22, rimandata). Il task riceve `run_key`, uguale a ogni tentativo, e `correlation_id`, diverso per ogni tentativo.

**Resta per `docker compose`:** `POST /jobs`, `GET /jobs/{job_id}` e i tre worker su Redis (flusso storico).

Dettagli e alternative scartate: [ADR 0001](adr/0001-coda-store-worker-gcp.md).
