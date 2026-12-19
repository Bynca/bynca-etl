# Sviluppo in locale

[← README](../README.md)

Installazione e avvio: [Avvio rapido](../README.md#avvio-rapido). Prima di ogni push: `uv run ruff check . && uv run ruff format --check . && uv run pytest -v`.

## Il collettore

Il flusso `main` raccoglie con il comando `prova` di [`bynca-collettore`](https://github.com/Bynca/bynca-collettore), installato come libreria ([ADR 0007](adr/0007-collettore-contratto-portabilita.md), #98). Gli altri flussi sono ancora simulati. Quale flusso usa quale comando: `COMANDI_COLLETTORE` in `src/etl/runs/facade.py`.

- **Installazione in locale:** il repo è privato, quindi `uv sync` usa le credenziali git di chi ha accesso all'organizzazione Bynca (per esempio dopo `gh auth setup-git`).
- **Quale versione:** il tag in `[tool.uv.sources]` di `pyproject.toml` (oggi `v0.1.0`), con il commit fissato in `uv.lock` ([ADR 0009](adr/0009-versioni-collettore.md)). Un merge sul collettore non entra qui da solo.
- **Aggiornare la versione:** dopo il rilascio nel collettore (tag e release, vedi il suo README), una PR qui che cambia `tag` ed esegue `uv lock --upgrade-package bynca-collettore`, con le righe del CHANGELOG del collettore nella descrizione. Si torna indietro rimettendo il tag di prima.
- **Quale versione gira:** `GET /health` risponde `"collettore": "X.Y.Z"`; gli eventi `run.*` delle raccolte portano `versione_collettore`.
- **Errori:** `ErroreTemporaneo` fa rispondere 500 e Cloud Tasks ritenta; `DatoNonValido`, `BudgetSuperato` ed `ErroreConfigurazione` chiudono la run come `failed`, senza ritentare.
- **Caricamento:** `main-load` legge `run/prova/<run_key>/manifest.json` e controlla le impronte dei file (inizio della #68); non scrive ancora nel database.

## Una run in locale

Lancia una run: in locale il task gira subito, nello stesso processo (`TASK_QUEUE_BACKEND=inline`).

```bash
curl -s -X POST localhost:8000/runs -H 'content-type: application/json' \
  -d "{\"flow\": \"main\", \"slot\": \"$(date -u +%Y-%m-%dT%H:%M:00Z)\"}"
# risposta: {"run_key": "main@...", "enqueued": true, "status": "completed"}
```

Ripetendo la stessa richiesta ottieni `"enqueued": false`: è lo stesso slot, quindi la stessa run. Aggiungi `"force": true` per rilanciarla.

**Lanci manuali su GCP:** usa `POST /runs` con `slot` o `force`. "Forza esecuzione" dello Scheduler (`gcloud scheduler jobs run`) va bene per una prova: la run prende l'ora attuale come slot e non occupa lo slot programmato successivo.

## Script SQL

Gli script in `db/` sono idempotenti: si rieseguono interi, sia per installare sia per aggiornare ([Aggiornare lo schema](monitoraggio-supabase.md#aggiornare-lo-schema)). Una colonna nuova si aggiunge in due punti:
- nel `create table if not exists`;
- in un `alter table ... add column if not exists`, per i database già creati.

Prima della PR provali su un Postgres usa e getta, come fa la CI:

```bash
docker run -d --rm --name pg-prova -e POSTGRES_PASSWORD=postgres -p 55432:5432 postgres:17
tools/prova_sql.sh --da origin/main postgresql://postgres:postgres@localhost:55432/postgres \
  db/monitoraggio.sql db/prova.sql db/societa.sql
docker stop pg-prova
```

## Configurazione

Variabili lette da `src/etl/config.py`. In locale arrivano da `.env`, in Cloud Run dalla definizione del servizio in Terraform.

| Variabile | Default | Significato |
|---|---|---|
| `APP_ENV` | `local` | Nome dell'ambiente, compare in `/health` |
| `LOG_LEVEL` | `INFO` | Livello dei log JSON |
| `FILES_DIR` | `./data/files` | Archivio dei file del crawler (PDF, Markdown, JSON). Su GCP è `/mnt/files`, cioè il bucket `<PROJECT_ID>-files` |
| `MAX_RETRIES` | `3` | Tentativi di `extract` sugli errori transitori |
| `RUN_LEDGER_BACKEND` | `memory` | Registro delle run: `memory` oppure `firestore` (su GCP) |
| `TASK_QUEUE_BACKEND` | `inline` | `inline` esegue il task subito; `cloudtasks` lo crea su Cloud Tasks (su GCP) |
| `GCP_PROJECT_ID`, `GCP_REGION` | vuoto, `europe-west1` | Solo su GCP, li imposta Terraform |
| `FLOWS` | `prezzi,comunicati,giornaliero` | Flussi ammessi. Su GCP viene da `infra/terraform/flussi.tf` |
| `TASKS_INVOKER_SA` | vuoto | Account che firma il token OIDC dei task, impostato da Terraform |
| `TASKS_TARGET_URL` | vuoto | URL del servizio per i task; se è vuoto si usa l'host della richiesta a `/runs` |
| `MAX_WAIT_MINUTES` | `15` | Oltre questa attesa la run diventa `skipped` |
| `LOCK_TTL_MINUTES` | `25` | Scadenza del lucchetto, maggiore del `dispatch_deadline` (20 minuti) |
| `DATABASE_URL` | vuoto | Secret. Indirizzo Postgres, password compresa; vuoto: database in memoria. Si salva con `tools/save_database_url.py` |
| `MONITORAGGIO_DATABASE_URL` | vuoto | Secret, solo per il job della copia del monitoraggio: [Monitoraggio su Supabase](monitoraggio-supabase.md). Le variabili `MONITORAGGIO_*` le imposta Terraform |
| `CRAWL4AI_API_KEY` | vuoto | Secret. Chiave di crawl4ai |
| `GEMINI_API_KEY` | vuoto | Secret. Chiave di Gemini Decision, scartato il 18/12: si toglie ([ADR 0010](adr/0010-cascata-e-modello-ai.md)) |

**Dove va cosa:**

| Tipo di valore | Dove |
|---|---|
| Configurazione non segreta | Variabili d'ambiente del servizio, in Terraform |
| Secret dell'app (token, password, chiavi di API) | Secret Manager su GCP, `.env` in locale. Mai nel repository, nei log o nello stato di Terraform |
| Valori personali (email per gli alert) | `TF_VAR_alert_email` nel `.env` locale e secret `ALERT_EMAIL` su GitHub. Non una variabile di GitHub: il repository è pubblico e le variabili si leggono nei log |
| Credenziali della CI verso GCP | Nessuna chiave: Workload Identity Federation (WIF) |

`.env` è in `.gitignore`. Nel repository va solo `.env.example`.

### Modelli Gemini e cache, per il crawler

> **Cosa resta e cosa esce.**
> - **Restano** Vertex AI e l'identità qui sotto: servono al modello AI (adattatore in `bynca-etl`) e alla bozza dello Snapshot ([ADR 0010](adr/0010-cascata-e-modello-ai.md)).
> - **Escono** il database Firestore `crawler`, perché il collettore tiene lo stato in file ([ADR 0007](adr/0007-collettore-contratto-portabilita.md)), e la chiave di Gemini Decision con l'account `gemini-decision-test`, perché Gemini Decision è scartato.

Stesso codice in locale e su Google Cloud, senza file di chiavi: cambia solo l'identità.

| | In locale | Su Google Cloud |
|---|---|---|
| Identità | il tuo account, una volta: `gcloud auth application-default login` | l'account di runtime, permessi in `infra/terraform/modelli.tf` |
| `GOOGLE_CLOUD_PROJECT` | `<PROJECT_ID>` | la imposta Terraform |
| `GOOGLE_CLOUD_LOCATION` | `eu` | `eu`: Flash è elaborato in Europa |
| `GOOGLE_GENAI_USE_VERTEXAI` | `true` | `true` |
| `FIRESTORE_DATABASE` | `crawler-dev`, database di prova | `crawler` |
| `GEMINI_API_KEY` | facoltativa, nel `.env` | secret `gemini-api-key` |

`FIRESTORE_DATABASE` va passato a mano, `firestore.Client(database=...)`: senza, si scrive in `(default)`, dove sta il registro delle run.

**Chiave di Gemini Decision** (#64), da togliere (ADR 0010): serviva solo a Decision, che non è su Vertex AI.

| Regola | Perché |
|---|---|
| Solo nel progetto di TEST, mai in un progetto nuovo | un progetto solo da sorvegliare |
| Console → API e servizi → Credenziali → Chiave API, limitata alla sola **Gemini API** | se esce, non apre altre API |
| Legata all'account `gemini-decision-test`, che non ha ruoli; mai a quello di runtime o di Terraform | Google la vuole legata a un account; chi la trovasse ne avrebbe i permessi |
| Il valore si carica come ogni secret ([sotto](#aggiungere-un-secret)) | mai in file, chat o stato di Terraform |
| Con la fatturazione attiva la Gemini API è prepagata: a credito zero risponde 402 | i crediti li carica la persona |

### Aggiungere un secret

Servono due PR, perché Cloud Run non parte se il secret non ha ancora un valore.

1. **Prima PR:** in `infra/terraform/` il secret, vuoto (esempi in `secrets.tf`), e il permesso di lettura per l'account di runtime.
2. **Dopo il merge, la persona** carica il valore dagli appunti, così non compare sullo schermo né nella cronologia. **L'ordine conta:** prima si incolla il comando nel terminale senza premere Invio, poi si copia il valore, poi si preme Invio.
   ```bash
   pbpaste | tr -d '\n' | gcloud secrets versions add <nome-del-secret> --data-file=- --project=<PROJECT_ID>
   ```
3. **Seconda PR:** Cloud Run lo riceve come variabile d'ambiente (`value_source.secret_key_ref` in `infra/terraform/main.tf`) e l'app lo legge in `src/etl/config.py` come `SecretStr`.

Per **cambiare** un valore si ripete il passo 2 e poi si rilancia il Deploy.
