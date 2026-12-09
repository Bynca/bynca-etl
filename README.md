# bynca-etl

Pipeline ETL asincrona e idempotente (extract → transform → load) su Google Cloud Run, in Python 3.12 con FastAPI.

> **Come leggere questo README.** Ogni sezione dice cosa vale **oggi**. Dove il lavoro non è ancora fatto c'è il rimando alla issue che lo completerà: chi chiude quella issue aggiorna la sezione nella stessa PR.

## Indice

1. [Cos'è](#cosè)
2. [Architettura](#architettura)
3. [Avvio in locale](#avvio-in-locale)
4. [Configurazione](#configurazione)
5. [Ambienti](#ambienti)
6. [Rilascio](#rilascio)
7. [Osservabilità](#osservabilità)
8. [Runbook](#runbook)
9. [Contribuire](#contribuire)
10. [Decisioni](#decisioni)

## Cos'è

Il servizio raccoglie periodicamente dati sulle società (EGM): elenco, comunicati, news e altri campi. Poi li normalizza e li salva senza duplicati.

| Fase | Cosa fa |
|---|---|
| `extract` | Legge le fonti; ritenta sugli errori transitori (`TransientExtractError`) |
| `transform` | Normalizza, deduplica, applica le regole di business |
| `load` | Scrive sullo store in modo idempotente |

**Stato del progetto (2026-12-09).** L'applicazione è ancora una "palestra":
- coda in memoria e store SQLite in `/tmp`, quindi i dati si perdono a ogni riavvio dell'istanza Cloud Run;
- fonti simulate;
- un solo ambiente, TEST.

L'architettura di destinazione è decisa negli ADR 0001–0004 e si realizza con le issue aperte, a partire da #2.

## Architettura

### Oggi

```
Cloud Scheduler (*/15, Europe/Rome) ──OIDC──► Cloud Run egm-mini-etl-api ── POST /jobs
                                                │
                                                └─ coda in memoria → extract → transform → load → SQLite (/tmp)
```

- Cloud Run è **privato**: solo chi ha `roles/run.invoker` può chiamarlo. Lo Scheduler usa l'account `egm-mini-etl-scheduler` con un token OIDC.
- Endpoint: `GET /health`, `POST /jobs`, `GET /jobs/{job_id}`.

### Destinazione (ADR 0001, realizzata in #2)

```mermaid
flowchart LR
  S[Cloud Scheduler] -- "POST /runs (OIDC)" --> A[Cloud Run]
  A -- "registra run_key = flusso + orario: queued" --> F[(Firestore: runs/run_key)]
  A -- "accoda" --> Q[Cloud Tasks etl-main<br/>1 task alla volta]
  Q -- "POST /tasks/tipo" --> A
  A -- "lucchetto, esecuzione, esito" --> F
```

- **Idempotenza del lancio:** la chiave `run_key` (flusso + orario previsto) impedisce due run uguali. Ogni tentativo ha il suo `correlation_id`.
- **Mai due run in parallelo sullo stesso flusso:** la coda ne esegue una alla volta. Una run che aspetta più di 15 minuti viene saltata (`skipped`). Con `force` si rilancia una run già completata.
- **Idempotenza della load:** è logica di business, decisa in ADR 0005 (#22, rimandata).

Dettagli e alternative scartate: [ADR 0001](docs/adr/0001-coda-store-worker-gcp.md).

## Avvio in locale

**Prerequisiti:** [uv](https://docs.astral.sh/uv/), e Docker solo per il flusso completo con Redis.

```bash
git clone https://github.com/Bynca/bynca-etl.git && cd bynca-etl
uv sync                       # crea .venv e installa le dipendenze
cp .env.example .env          # configurazione locale (sezione "Configurazione")
uv run ruff check . && uv run ruff format --check .
uv run pytest -v
```

### API da sola, con la coda in memoria

```bash
uv run uvicorn etl.api:app --app-dir src --reload
curl -s localhost:8000/health
```

Con la coda in memoria i worker non girano: la job resta `queued`. Va bene per provare l'API.

### Flusso completo con Redis e i tre worker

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
| `REDIS_URL` | `redis://localhost:6379/0` | Solo con `QUEUE_BACKEND=redis` |
| `MAX_RETRIES` | `3` | Tentativi di `extract` sugli errori transitori |

**Dove va cosa:**

| Tipo di valore | Dove |
|---|---|
| Configurazione non segreta | Variabili d'ambiente del servizio, in Terraform |
| Secret (token, password, chiavi di API) | Secret Manager, mai nel repository né nei log. Da realizzare in #13 |
| Valori personali (email per gli alert) | Variabili del GitHub Environment, passate a Terraform come `TF_VAR_*` |
| Credenziali della CI verso GCP | Nessuna chiave: Workload Identity Federation (WIF) |

`.env` è in `.gitignore`. Nel repository va solo `.env.example`.

## Ambienti

Un progetto GCP per ambiente, stesso codice Terraform ([ADR 0002](docs/adr/0002-ambienti-infrastruttura-come-codice.md)).

| Ambiente | Progetto | Stato |
|---|---|---|
| `test` | progetto attuale (vedi `infra/terraform/terraform.tfvars`) | Attivo. Budget `egm-mini-etl-test`, 10 €/mese, solo avvisi |
| `prod` | da creare (#9) | Si crea insieme al bootstrap (#8) |

**I tre livelli:**

| Livello | Cosa | Chi |
|---|---|---|
| 0 · Progetto | Progetto, fatturazione, budget | La persona |
| 1 · Bootstrap | API di base, bucket dello stato, WIF, account Terraform | La persona, con `tools/bootstrap/bootstrap.py --env <env>` (#8) |
| 2 · Ambiente | Tutto il resto | La pipeline, con `terraform apply` (#21) |

**Oggi:** lo stato Terraform è solo sul Mac della persona e `terraform apply` si lancia a mano:

```bash
set -a && source .env && set +a
cd infra/terraform && terraform init && terraform plan
```

> Da completare:
> - procedura "nuovo ambiente" passo per passo (#8);
> - stato remoto su GCS e sua migrazione (#6);
> - identità della CI per ambiente (#7).

## Rilascio

GitHub Flow ([ADR 0003](docs/adr/0003-rilascio-ci-cd.md)):

```
feat/<issue>-<slug> ──PR──► main ──(automatico)──► TEST
                              └── tag vX.Y.Z ──(avvio manuale, poi approvazione)──► PROD
```

- Ogni modifica parte da una issue e arriva su `main` **solo tramite PR**. `main` è protetto: servono i controlli `test` e `docker-build` verdi e non sono ammessi push diretti, nemmeno dagli admin.
- **CI** (`.github/workflows/ci.yml`), a ogni PR e push su `main`: lint, test, build Docker.
- **Deploy** (`.github/workflows/deploy.yml`): oggi solo manuale da `main` (Actions → Deploy → Run workflow), con WIF che accetta solo questo repository.

> Da completare:
> - piano Terraform sulle PR e controllo settimanale delle derive (#21);
> - rilascio TEST automatico al merge (#10);
> - rilascio PROD dal tag con promozione per digest e rollback (#11).

## Osservabilità

Log JSON su stdout, uno per riga, con il campo `severity` letto da Cloud Logging ([ADR 0004](docs/adr/0004-osservabilita-monitoraggio.md)).

**Query pronte** (Cloud Logging → Esplora log):

```
resource.type="cloud_run_revision"
resource.labels.service_name="egm-mini-etl-api"
severity>=WARNING
```

```
resource.type="cloud_run_revision"
jsonPayload.job_id="<job_id>"
```

**Chiedere a Claude:** l'MCP `gcp-observability` (in `.mcp.json`) e le skill `cloud-logging-query-generation` e `cloud-monitoring-alert-configuration` permettono di chiedere in linguaggio naturale, per esempio "mostrami gli errori dell'ultima ora".

> Da completare:
> - `run_key` e `correlation_id` su ogni riga, eventi `run.*` e query per run (#20);
> - link alla dashboard `EGM Mini ETL` (#5).

## Runbook

Una sottosezione per ogni alert. Ogni email di alert ha un link alla sua sottosezione. Gli alert si realizzano in #4, che completa questa sezione: per ognuno **cosa significa**, **come verificare** e **cosa fare**.

### Run fallita
Almeno un `run.failed` in 15 minuti. *Da completare in #4.*

### Run saltate
Almeno 3 `run.skipped` in un'ora: la coda è bloccata o le run durano troppo. *Da completare in #4.*

### Run lenta
Durata p95 sopra i 15 minuti: ci si avvicina al limite di 20 minuti. *Da completare in #4.*

### Nessuna run riuscita
Nessun `run.completed` in 60 minuti: Scheduler fermo, servizio rotto o permessi persi. *Da completare in #4.*

### Coda che cresce
Più di 2 task in coda per 30 minuti. *Da completare in #4.*

### Errori del servizio
Risposte 5xx in 15 minuti. *Da completare in #4.*

### Scheduler
Lo Scheduler non riesce a chiamare il servizio. *Da completare in #4.*

### Budget
Spesa oltre una soglia del budget. Verifica in Fatturazione → Report, filtrando per servizio. *Da completare in #4.*

## Contribuire

1. **Parti da una issue.** Le issue sono il contesto persistente del lavoro e usano il template `.github/ISSUE_TEMPLATE/factory.yml`: tipo, priorità, descrizione, criteri di accettazione con la loro prova, regole di validazione, quando fermarsi, perimetro, dipendenze.
2. **Etichette:**

   | Etichetta | Significato |
   |---|---|
   | `tipo:*` | Tipo di lavoro |
   | `priorità:P0`–`P3` | P0 è la più alta |
   | `rischio:*` | Rischio della modifica |
   | `mio` | Lavoro che può fare solo una persona |
   | `attende-via` | C'è un costo: serve il via esplicito |
   | `decisione-aperta` | Decisione senza esito |

   Le issue di tipo `architettura` o `decisione` aperte bloccano lo sviluppo della loro area.
3. **Branch** da `main`: `feat/<issue>-<slug>`, `fix/…`, `docs/…`, `chore/…`.
4. **Commit** in stile [Conventional Commits](https://www.conventionalcommits.org/), con `Refs #<issue>`.
5. **Prima di ogni push:**
   ```bash
   uv run ruff check . && uv run ruff format --check . && uv run pytest -v
   ```
6. **PR** verso `main` con `Closes #<issue>`. Se cambi un flusso, aggiorna la sezione del README nella stessa PR.
7. **Mai** nel repository: `.env`, `infra/terraform/.terraform/`, `*.tfstate*`, chiavi JSON, secret, email personali.

**Harness Claude Code:** `.claude/` contiene agenti, skill e impostazioni del progetto, e `CLAUDE.md` contiene le istruzioni per l'agente. Gli MCP sono in `.mcp.json`. I componenti di terzi e le loro licenze sono elencati in [`.claude/THIRD_PARTY_NOTICES.md`](.claude/THIRD_PARTY_NOTICES.md).

## Decisioni

| ADR | Titolo | Stato |
|---|---|---|
| [0001](docs/adr/0001-coda-store-worker-gcp.md) | Lancio, serializzazione ed esecuzione delle run su GCP | Accettato (#1) |
| [0002](docs/adr/0002-ambienti-infrastruttura-come-codice.md) | Ambienti e infrastruttura come codice | Accettato (#17) |
| [0003](docs/adr/0003-rilascio-ci-cd.md) | Rilascio CI/CD | Accettato (#18) |
| [0004](docs/adr/0004-osservabilita-monitoraggio.md) | Osservabilità e monitoraggio | Accettato (#19) |
| 0005 | Idempotenza della load e store dei dati di business | Rimandata (#22) |
