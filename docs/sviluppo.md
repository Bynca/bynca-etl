# Sviluppo in locale

[← README](../README.md)

**Prerequisiti:** [uv](https://docs.astral.sh/uv/), e Docker solo per il flusso completo con Redis.

```bash
git clone https://github.com/Bynca/bynca-etl.git && cd bynca-etl
uv sync                       # crea .venv e installa le dipendenze
cp .env.example .env          # configurazione locale (vedi Configurazione)
uv run ruff check . && uv run ruff format --check .
uv run pytest -v
```

## API da sola, con la coda in memoria

```bash
uv run uvicorn etl.api:app --app-dir src --reload
curl -s localhost:8000/health
```

Lancia una run: in locale il task gira subito, nello stesso processo (`TASK_QUEUE_BACKEND=inline`).

```bash
curl -s -X POST localhost:8000/runs -H 'content-type: application/json' \
  -d "{\"flow\": \"main\", \"slot\": \"$(date -u +%Y-%m-%dT%H:%M:00Z)\"}"
# risposta: {"run_key": "main@...", "enqueued": true, "status": "completed"}
```

Ripetendo la stessa richiesta ottieni `"enqueued": false`: è lo stesso slot, quindi la stessa run. Aggiungi `"force": true` per rilanciarla.

**Lanci manuali su GCP:** usa `POST /runs` con `slot` o `force`. "Forza esecuzione" dello Scheduler (`gcloud scheduler jobs run`) va bene per una prova: la run prende l'ora attuale come slot e non occupa lo slot programmato successivo.

## Flusso completo con Redis e i tre worker

Se `docker compose` non esiste sul tuo sistema, usa `docker-compose`, con il trattino: i comandi sono gli stessi.

```bash
docker compose up --build
curl -s -X POST localhost:8000/jobs -H 'content-type: application/json' -d '{}'
# risposta: {"job_id": "<id>", "status": "queued"}
curl -s localhost:8000/jobs/<id>    # dopo qualche secondo: "completed"
docker compose down
```

Per simulare un errore transitorio, nel corpo della richiesta metti `{"simulate_transient_error": true}`.

## Configurazione

Variabili lette da `src/etl/config.py`. In locale arrivano da `.env`, in Cloud Run dalla definizione del servizio in Terraform.

| Variabile | Default | Significato |
|---|---|---|
| `APP_ENV` | `local` | Nome dell'ambiente, compare in `/health` |
| `LOG_LEVEL` | `INFO` | Livello dei log JSON |
| `QUEUE_BACKEND` | `memory` | `memory` oppure `redis` |
| `STORE_BACKEND` | `sqlite` | Unico valore oggi |
| `SQLITE_PATH` | `./data/egm_mini_etl.db` | File SQLite |
| `FILES_DIR` | `./data/files` | Archivio dei file del crawler (PDF, Markdown, JSON). Su GCP è `/mnt/files`, cioè il bucket `<PROJECT_ID>-files` |
| `REDIS_URL` | `redis://localhost:6379/0` | Solo con `QUEUE_BACKEND=redis` |
| `MAX_RETRIES` | `3` | Tentativi di `extract` sugli errori transitori |
| `RUN_LEDGER_BACKEND` | `memory` | Registro delle run: `memory` oppure `firestore` (su GCP) |
| `TASK_QUEUE_BACKEND` | `inline` | `inline` esegue il task subito; `cloudtasks` lo crea su Cloud Tasks (su GCP) |
| `GCP_PROJECT_ID`, `GCP_REGION` | vuoto, `europe-west1` | Solo su GCP, li imposta Terraform |
| `FLOWS` | `prezzi,comunicati,giornaliero` | Flussi ammessi. Su GCP viene da `infra/terraform/flussi.tf` |
| `TASKS_INVOKER_SA` | vuoto | Account che firma il token OIDC dei task, impostato da Terraform |
| `TASKS_TARGET_URL` | vuoto | URL del servizio per i task; se è vuoto si usa l'host della richiesta a `/runs` |
| `MAX_WAIT_MINUTES` | `15` | Oltre questa attesa la run diventa `skipped` |
| `DATABASE_URL` | vuoto | Indirizzo Postgres, password compresa: un secret. Vuoto: database in memoria. Si salva con `tools/save_database_url.py` |
| `CRAWL4AI_API_KEY` | vuoto | Chiave di crawl4ai: un secret, su GCP arriva da Secret Manager |
| `LOCK_TTL_MINUTES` | `25` | Scadenza del lucchetto, maggiore del `dispatch_deadline` (20 minuti) |

**Dove va cosa:**

| Tipo di valore | Dove |
|---|---|
| Configurazione non segreta | Variabili d'ambiente del servizio, in Terraform |
| Secret dell'app (token, password, chiavi di API) | Secret Manager su GCP, `.env` in locale. Mai nel repository, nei log o nello stato di Terraform |
| Valori personali (email per gli alert) | `TF_VAR_alert_email` nel `.env` locale e secret `ALERT_EMAIL` su GitHub. Non una variabile di GitHub: il repository è pubblico e le variabili si leggono nei log |
| Credenziali della CI verso GCP | Nessuna chiave: Workload Identity Federation (WIF) |

`.env` è in `.gitignore`. Nel repository va solo `.env.example`.

### Modelli Gemini e cache, per il crawler

Il codice è lo stesso in locale e su Google Cloud, senza file di chiavi: cambia solo l'identità.

- **In locale** ti colleghi con il tuo account, una volta sola: `gcloud auth application-default login`.
- **Su Google Cloud** si usa da solo l'account di runtime, con i permessi dati da Terraform (`infra/terraform/modelli.tf`).

| Variabile | In locale | Su Google Cloud |
|---|---|---|
| `GOOGLE_CLOUD_PROJECT` | `<PROJECT_ID>` | la imposta Terraform |
| `GOOGLE_CLOUD_LOCATION` | `eu` | `eu`: Flash è elaborato in Europa |
| `GOOGLE_GENAI_USE_VERTEXAI` | `true` | `true` |
| `FIRESTORE_DATABASE` | `crawler-dev`, database di prova | `crawler` |
| `GEMINI_API_KEY` | chiave di [AI Studio](https://aistudio.google.com/apikey), nel `.env` | secret `gemini-api-key` |

La chiave serve solo a Gemini Decision, che non è ancora su Vertex AI: lì vanno solo documenti pubblici. `FIRESTORE_DATABASE` va passato a mano, `firestore.Client(database=...)`: senza, si scrive in `(default)`, dove sta il registro delle run.

### Aggiungere un secret

Servono due PR, perché Cloud Run non parte se il secret non ha ancora un valore.

1. **Prima PR:** in `infra/terraform/` il secret, vuoto (esempi in `secrets.tf`), e il permesso di lettura per l'account di runtime.
2. **Dopo il merge, la persona** carica il valore dagli appunti, così non compare sullo schermo né nella cronologia. **L'ordine conta:** prima si incolla il comando nel terminale senza premere Invio, poi si copia il valore, poi si preme Invio.
   ```bash
   pbpaste | tr -d '\n' | gcloud secrets versions add <nome-del-secret> --data-file=- --project=<PROJECT_ID>
   ```
3. **Seconda PR:** Cloud Run lo riceve come variabile d'ambiente (`value_source.secret_key_ref` in `infra/terraform/main.tf`) e l'app lo legge in `src/etl/config.py` come `SecretStr`.

Per **cambiare** un valore si ripete il passo 2 e poi si rilancia il Deploy.
