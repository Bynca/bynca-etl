# Architettura

[← README](../README.md)

Quali flussi ci sono, quando partono e cosa succede se qualcosa va storto: [Flussi](flussi.md).

```mermaid
flowchart LR
  S[Cloud Scheduler<br/>un orario per flusso] -- "POST /runs (OIDC)" --> A[Cloud Run egm-mini-etl-api]
  A -- "register: queued" --> F[(Firestore runs/run_key)]
  A -- "crea task" --> Q[Cloud Tasks<br/>una coda per flusso]
  Q -- "POST /tasks/flusso (OIDC)" --> A
  A -- "claim, lavoro, esito" --> F
  A -- "a cascata: crea task" --> L[Cloud Tasks etl-load<br/>1 task alla volta]
  L -- "POST /tasks/flusso-load (OIDC)" --> A
  A -- "file" --> B[(Archivio)]
  A -- "righe" --> D[(Postgres)]
```

| Passo | Cosa succede |
|---|---|
| `POST /runs` | Calcola `run_key = flusso@slot`, con lo slot in UTC arrotondato al minuto. Lo slot viene dall'header `X-CloudScheduler-ScheduleTime` oppure da `slot` nel corpo. Se l'header è nel futuro (lancio manuale dello Scheduler, che manda l'orario della prossima esecuzione) lo slot è l'ora attuale e nel log c'è l'evento `run.manual` (#28). Registra la run come `queued` e crea un task, solo se la run non è già in coda, in corso o chiusa |
| Cloud Tasks `etl-<flusso>` | Consegna **un task alla volta** (`max_concurrent_dispatches = 1`). Se la risposta è `500`, ritenta fino a 3 volte |
| `POST /tasks/<flusso>` | Se la run aspetta da più di `MAX_WAIT` (15 minuti) diventa `skipped`. Altrimenti prende il lucchetto (25 minuti), raccoglie, salva nell'archivio e lancia `<flusso>-load`. Si chiude come `completed` oppure `failed` |
| `POST /tasks/<flusso>-load` | Una run a sé: carica nel database dall'archivio. Non si salta mai per attesa |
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

**Schema `etl` (ADR 0005, #69):** nel Supabase di laboratorio l'ETL scriverà solo con `etl.applica_lotto(lotto)`, che applica le regole dell'ADR in una transazione, con il ruolo `etl_scrittore` che non vede le tabelle. Si crea a mano nell'SQL Editor con `db/etl.sql` e si prova con `db/etl_verifica.sql`, che non lascia tracce. La tabella di destinazione `prova.societa_oggi` fa le veci di una tabella della webapp.

**Idempotenza della load:** ogni riga ha una chiave naturale e una già presente non si riscrive. Il task riceve `run_key`, uguale a ogni tentativo, e `correlation_id`, diverso per ogni tentativo.

**Resta per `docker compose`:** `POST /jobs`, `GET /jobs/{job_id}` e i tre worker su Redis (flusso storico).

Dettagli e alternative scartate: [ADR 0001](adr/0001-coda-store-worker-gcp.md).
