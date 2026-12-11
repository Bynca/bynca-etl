# Architettura

[← README](../README.md)

```mermaid
flowchart LR
  S[Cloud Scheduler<br/>*/15 Europe/Rome] -- "POST /runs (OIDC)" --> A[Cloud Run egm-mini-etl-api]
  A -- "register: queued" --> F[(Firestore runs/run_key)]
  A -- "crea task" --> Q[Cloud Tasks etl-main<br/>1 task alla volta]
  Q -- "POST /tasks/main (OIDC)" --> A
  A -- "claim, lavoro, esito" --> F
  A -- "a cascata: crea task" --> L[Cloud Tasks etl-load<br/>1 task alla volta]
  L -- "POST /tasks/load (OIDC)" --> A
  A -- "file" --> B[(Archivio)]
  A -- "righe" --> D[(Postgres)]
```

| Passo | Cosa succede |
|---|---|
| `POST /runs` | Calcola `run_key = flusso@slot`, con lo slot in UTC arrotondato al minuto. Lo slot viene dall'header `X-CloudScheduler-ScheduleTime` oppure da `slot` nel corpo. Se l'header è nel futuro (lancio manuale dello Scheduler, che manda l'orario della prossima esecuzione) lo slot è l'ora attuale e nel log c'è l'evento `run.manual` (#28). Registra la run come `queued` e crea un task, solo se la run non è già in coda, in corso o chiusa |
| Cloud Tasks `etl-main` | Consegna **un task alla volta** (`max_concurrent_dispatches = 1`). Se la risposta è `500`, ritenta fino a 3 volte |
| `POST /tasks/main` | Se la run aspetta da più di `MAX_WAIT` (15 minuti) diventa `skipped`. Altrimenti prende il lucchetto (25 minuti), **raccoglie** (extract → transform) e salva i file nell'archivio. Poi lancia la run `load` e si chiude come `completed` oppure `failed`. Se i file della run ci sono già, non raccoglie di nuovo |
| `POST /tasks/load` | Una run a sé (`load@slot`), con la sua coda: **carica** nel database i dati dall'archivio. Non si salta mai per attesa. Se il database non risponde si ritenta solo lei |
| `force: true` | Rilancia una run `completed`, `skipped` o `failed` con la stessa `run_key`, sempre passando dalla coda. Nel registro resta `forced = true` |

**Stati di una run:** `queued` → `running` → `completed`, `failed` oppure `skipped`.

**Esiti di `/tasks`:**

| Esito | Codice HTTP | Quando |
|---|---|---|
| `completed` | 200 | La run è finita bene |
| `skipped` | 200 | La run ha aspettato troppo |
| `duplicate` | 200 | La run è già in corso con lucchetto valido, oppure è già chiusa |
| `failed` | 500 | Errore: Cloud Tasks ritenta |

**Orari: si salva in UTC, si ragiona e si mostra in ora italiana.**

| Dove | Ora |
|---|---|
| Database, file, log, `run_key` | UTC: ogni istante è unico. In ora italiana, al cambio di ottobre, le 2:30 di notte capitano due volte |
| Scheduler | italiana, cambio dell'ora compreso |
| Dashboard e viste del database (`..._ora_italiana`) | italiana |
| Regole di lavoro: che giorno è, se la borsa è aperta | italiana, **sempre** con `ora_italiana()` di `src/etl/orario.py`. Mai `.date()` su un orario UTC: dopo mezzanotte dà il giorno prima |

**Archivio dei file:** il programma salva PDF, Markdown e JSON nella cartella `FILES_DIR`, come file normali. In locale è `./data/files`; su GCP la stessa cartella è il bucket `<PROJECT_ID>-files`, quindi i file restano anche quando l'istanza si spegne. Come organizzarli non è ancora deciso (#22, #41). Tre limiti, perché sotto c'è un bucket:
- due scritture insieme sullo stesso file: vince l'ultima, senza avviso;
- non ci va un database SQLite;
- i file temporanei vanno in `/tmp`.

**Prova in corso (#53):** i dati sono simulati (`src/etl/domain/simulation.py`) e le tabelle provvisorie (`db/prova.sql`). Le scelte definitive vanno nell'ADR 0005 (#22).

**Idempotenza della load:** ogni riga ha una chiave naturale e una già presente non si riscrive. Il task riceve `run_key`, uguale a ogni tentativo, e `correlation_id`, diverso per ogni tentativo.

**Resta per `docker compose`:** `POST /jobs`, `GET /jobs/{job_id}` e i tre worker su Redis (flusso storico).

Dettagli e alternative scartate: [ADR 0001](adr/0001-coda-store-worker-gcp.md).
