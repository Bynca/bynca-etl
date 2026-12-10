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

**Stato del progetto.**
- Le run sono serializzate con Cloud Tasks e registrate su Firestore (ADR 0001, #2).
- Lo store dei dati di business su GCP è ancora SQLite in `/tmp`, quindi **effimero**: si perde a ogni nuova istanza di Cloud Run. Dove salvarlo si decide in ADR 0005 (#22).
- Log con il contesto della run, errori raccolti da Error Reporting e 7 alert via email, ognuno con il suo runbook (ADR 0004, #20, #4).
- Le fonti sono simulate.
- C'è un solo ambiente, TEST. Lo stato di Terraform è su GCS (#6), ma l'`apply` si lancia ancora a mano (#21).

## Architettura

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

**Idempotenza della load:** è logica di business ed è decisa in ADR 0005 (#22, rimandata). Il task riceve `run_key`, uguale a ogni tentativo, e `correlation_id`, diverso per ogni tentativo.

**Resta per `docker compose`:** `POST /jobs`, `GET /jobs/{job_id}` e i tre worker su Redis (flusso storico).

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

Lancia una run: in locale il task gira subito, nello stesso processo (`TASK_QUEUE_BACKEND=inline`).

```bash
curl -s -X POST localhost:8000/runs -H 'content-type: application/json' \
  -d "{\"flow\": \"main\", \"slot\": \"$(date -u +%Y-%m-%dT%H:%M:00Z)\"}"
# risposta: {"run_key": "main@...", "enqueued": true, "status": "completed"}
```

Ripetendo la stessa richiesta ottieni `"enqueued": false`: è lo stesso slot, quindi la stessa run. Aggiungi `"force": true` per rilanciarla.

**Lanci manuali su GCP:** usa `POST /runs` con `slot` o `force`. "Forza esecuzione" dello Scheduler (`gcloud scheduler jobs run`) va bene per una prova: la run prende l'ora attuale come slot e non occupa lo slot programmato successivo.

### Flusso completo con Redis e i tre worker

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
| `REDIS_URL` | `redis://localhost:6379/0` | Solo con `QUEUE_BACKEND=redis` |
| `MAX_RETRIES` | `3` | Tentativi di `extract` sugli errori transitori |
| `RUN_LEDGER_BACKEND` | `memory` | Registro delle run: `memory` oppure `firestore` (su GCP) |
| `TASK_QUEUE_BACKEND` | `inline` | `inline` esegue il task subito; `cloudtasks` lo crea su Cloud Tasks (su GCP) |
| `GCP_PROJECT_ID`, `GCP_REGION` | vuoto, `europe-west1` | Solo su GCP, li imposta Terraform |
| `TASKS_INVOKER_SA` | vuoto | Account che firma il token OIDC dei task, impostato da Terraform |
| `TASKS_TARGET_URL` | vuoto | URL del servizio per i task; se è vuoto si usa l'host della richiesta a `/runs` |
| `MAX_WAIT_MINUTES` | `15` | Oltre questa attesa la run diventa `skipped` |
| `LOCK_TTL_MINUTES` | `25` | Scadenza del lucchetto, maggiore del `dispatch_deadline` (20 minuti) |

**Dove va cosa:**

| Tipo di valore | Dove |
|---|---|
| Configurazione non segreta | Variabili d'ambiente del servizio, in Terraform |
| Secret (token, password, chiavi di API) | Secret Manager, mai nel repository né nei log. Da realizzare in #13 |
| Valori personali (email per gli alert) | Oggi `TF_VAR_alert_email` nel `.env` locale; con #21 una variabile del GitHub Environment, passata a Terraform come `TF_VAR_*` |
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
| 1 · Bootstrap | Bucket dello stato (`--step state`, #6); pool e provider WIF, account `terraform-plan` e `terraform-apply` (`--step wif`, #7); API di base (#8) | La persona, con `tools/bootstrap/bootstrap.py` |
| 2 · Ambiente | Tutto il resto | La pipeline, con `terraform apply` (#21) |

**Stato di Terraform.** Sta nel bucket `<PROJECT_ID>-tfstate`, nella cartella dell'ambiente (`test/`), con le versioni attive: se un salvataggio si rovina, si torna a quello prima. Lo crea il bootstrap, che si può rilanciare senza danni:

```bash
uv run python tools/bootstrap/bootstrap.py --step state --dry-run   # mostra cosa farebbe
uv run python tools/bootstrap/bootstrap.py --step state             # "Nessuna modifica" se c'è già
```

Il file `infra/terraform/envs/<env>.gcs.tfbackend` dice a Terraform quale bucket e quale cartella usare. Così lo stato è lo stesso da qualsiasi macchina e, con #21, dalla pipeline.

**Oggi** `terraform apply` si lancia a mano. Il `.env` deve contenere `TF_VAR_alert_email`: senza, `terraform plan` chiede l'indirizzo.

```bash
set -a && source .env && set +a
cd infra/terraform && terraform init -backend-config=envs/test.gcs.tfbackend
terraform plan -out=tfplan && terraform apply tfplan && rm tfplan
```

Due persone (o la persona e la pipeline) non possono fare `apply` insieme: il backend GCS blocca lo stato durante l'operazione.

**Identità della pipeline** (ADR 0002, #7). GitHub Actions entra in GCP con WIF, senza chiavi. Il provider accetta solo questo repository; ogni account limita anche il ref:

| Account | Gestito da | Permessi | Da quale ref |
|---|---|---|---|
| `terraform-plan` | bootstrap | sola lettura (`viewer`, `iam.securityReviewer`); legge lo stato senza lucchetto (`plan -lock=false`) | qualsiasi (piani sulle PR, #21) |
| `terraform-apply` | bootstrap | i servizi gestiti da Terraform, più `projectIamAdmin` per i ruoli di runtime; scrive lo stato | `refs/heads/main` |
| `egm-mini-etl-deploy` | Terraform | `run.developer` sul solo servizio, `artifactregistry.writer` sul solo repository, `serviceAccountUser` sul solo account di runtime; sul progetto solo `run.viewer` (sola lettura), perché `gcloud run deploy` legge lo stato dell'operazione | `refs/heads/main` |

Pool, provider e i due account di Terraform stanno nel bootstrap e non in Terraform: sono le credenziali con cui la pipeline lancia Terraform, e un errore di Terraform non deve poterle togliere. I ruoli sono le costanti `PLAN` e `APPLY` in `tools/bootstrap/bootstrap.py`: se Terraform gestisce un servizio nuovo, si aggiunge lì il suo ruolo e si rilancia `--step wif`.

Dopo l'`apply`, `terraform plan` deve rispondere "No changes". Le modifiche a `infra/terraform/` passano comunque da una PR.

> Da completare:
> - procedura "nuovo ambiente" passo per passo (#8);

## Rilascio

GitHub Flow ([ADR 0003](docs/adr/0003-rilascio-ci-cd.md)):

```
feat/<issue>-<slug> ──PR──► main ──(automatico)──► TEST
                              └── tag vX.Y.Z ──(avvio manuale, poi approvazione)──► PROD
```

- Ogni modifica parte da una issue e arriva su `main` **solo tramite PR**. `main` è protetto: servono i controlli `test` e `docker-build` verdi e non sono ammessi push diretti, nemmeno dagli admin.
- **CI** (`.github/workflows/ci.yml`), a ogni PR e push su `main`: lint, test, build Docker.
- **Deploy** (`.github/workflows/deploy.yml`): oggi solo manuale da `main` (Actions → Deploy → Run workflow). L'account di deploy si può usare solo da `refs/heads/main` (#7).

> Da completare:
> - piano Terraform sulle PR e controllo settimanale delle derive (#21);
> - rilascio TEST automatico al merge (#10);
> - rilascio PROD dal tag con promozione per digest e rollback (#11).

## Osservabilità

Log JSON su stdout, uno per riga, con il campo `severity` letto da Cloud Logging ([ADR 0004](docs/adr/0004-osservabilita-monitoraggio.md)).

- **Contesto della run:** quando un task prende il lucchetto, ogni riga emessa durante la run, anche dalla logica di business, riporta `run_key`, `correlation_id`, `flow` e `task_type` senza passarli a mano (`etl.logging.log_context`).
- **Trace:** il campo `logging.googleapis.com/trace` viene dall'header `X-Cloud-Trace-Context`, quindi in Esplora log le righe di una richiesta si raggruppano.
- **Errori:** lo stack trace sta nel campo `exception`, che Error Reporting riconosce.

**Eventi del ciclo di vita** (campo `event`):

| Evento | Livello | Quando |
|---|---|---|
| `run.queued` | INFO | La run è registrata e il task creato |
| `run.started` | INFO | Il task ha preso il lucchetto (`attempt`) |
| `run.completed` | INFO | Run finita (`duration_ms`) |
| `run.failed` | ERROR | Run fallita (`error`, stack trace): Cloud Tasks ritenta |
| `run.skipped` | WARNING | `reason=max_wait`: la run ha aspettato troppo ed è `skipped` nel registro |
| `run.duplicate` | INFO | Richiesta scartata, stato invariato. `reason`: `already_registered`, `running`, `closed` |
| `run.duplicate` | WARNING | `reason=unknown_run`: task per una run che non è nel registro |
| `run.manual` | INFO | Lancio manuale dello Scheduler: lo slot diventa l'ora attuale (#28) |

`completed`, `failed` e `skipped` corrispondono sempre allo stato in Firestore. `run.duplicate` e `run.manual` restano fuori da metriche e alert.

**Query pronte** (Cloud Logging → Esplora log):

```
resource.type="cloud_run_revision"
resource.labels.service_name="egm-mini-etl-api"
severity>=WARNING
```

```
resource.type="cloud_run_revision"
jsonPayload.run_key="main@2026-12-09T10:15:00+00:00"
```

```
resource.type="cloud_run_revision"
jsonPayload.event="run.duplicate"
```

Lo stato di una run è nel documento Firestore `runs/<run_key>`: console → Firestore → collezione `runs`.

**Dashboard `EGM Mini ETL`** (Cloud Monitoring → Dashboard, #5). È il primo posto dove guardare. In alto i numeri delle ultime 24 ore: se run fallite, run saltate e task in coda sono a 0 e non ci sono alert aperti, va tutto bene. Sotto: run per esito con la tabella "Ultime run" (ora, `run_key`, esito, durata, errore), durata media e p95 con la tabella "Run più lente", problemi con la causa, alert aperti, tentativi dello Scheduler per codice HTTP, richieste al servizio e il dettaglio dei log `WARNING` e superiori. Il link per l'ambiente lo stampa Terraform: `terraform -chdir=infra/terraform output dashboard_url`. Imposta il periodo in alto a destra su "Ultimo giorno": se resta un periodo fisso, i riquadri sembrano vuoti. Le tabelle sono query SQL di Log Analytics e contengono i log dal 2026-12-10 alle 16:52 UTC in poi. La dashboard è in `infra/terraform/dashboard.json.tftpl`, nel formato JSON della console: le modifiche fatte dalla pagina (salvataggio automatico) si perdono al primo `apply`.

**Altri posti dove guardare** (sostituisci `<PROJECT_ID>`):

| Cosa | Dove nella console |
|---|---|
| Esecuzioni dello Scheduler ed esito | Cloud Scheduler → `egm-mini-etl-schedule` → Log |
| Storico delle run: stato, tentativi, errori | Firestore → database `(default)` → collezione `runs` |
| Task in attesa e tentativi | Cloud Tasks → `europe-west1` → `etl-main` |
| Richieste, 5xx, latenza, istanze | Cloud Run → `egm-mini-etl-api` → Metriche |
| Eventi delle run | Esplora log, query `resource.type="cloud_run_revision"` e `jsonPayload.event:*` |
| Errori raggruppati con lo stack trace | Error Reporting |
| Alert aperti e storico degli incidenti | Monitoring → Alerting |
| Metriche delle run (`etl/run_count`, `etl/run_duration`) | Monitoring → Metrics Explorer, metriche `logging/user/etl/*` |

Per esempio: `https://console.cloud.google.com/firestore/databases/-default-/data/panel/runs?project=<PROJECT_ID>`.

**Chiedere a Claude:** l'MCP `gcp-observability` (in `.mcp.json`) e le skill `cloud-logging-query-generation` e `cloud-monitoring-alert-configuration` permettono di chiedere in linguaggio naturale, per esempio "mostrami gli errori dell'ultima ora".


## Runbook

Una sottosezione per ogni alert (`infra/terraform/monitoring.tf`, ADR 0004). Ogni email di alert ha un link alla sua sottosezione. Gli alert arrivano all'indirizzo di `TF_VAR_alert_email` (mai nei file versionati). Le soglie sono nella variabile `alert_thresholds`.

Ogni alert manda due email: "Alert firing" quando scatta e "Alert recovered" quando la condizione non è più vera. Per esempio, se nei 15 minuti successivi non ci sono altre run fallite, "Run fallita" si chiude da solo. Se arriva "recovered" e il dato in Firestore è a posto, non c'è altro da fare.

Query di partenza in Esplora log, per tutte le sottosezioni:

```
resource.type="cloud_run_revision"
resource.labels.service_name="egm-mini-etl-api"
jsonPayload.event:"run."
```

### Run fallita
- **Cosa significa:** almeno un `run.failed` in 15 minuti. La run è `failed` in Firestore e Cloud Tasks la ritenta fino a 3 volte.
- **Come verificare:** Error Reporting mostra l'errore raggruppato con lo stack trace. Nei log filtra per `jsonPayload.run_key="<run_key>"`. In Firestore, `runs/<run_key>` ha `error` e `attempts`.
- **Cosa fare:** se l'errore è transitorio (rete, servizio esterno) e un ritentativo ha poi dato `run.completed`, non serve niente. Se è un errore di dati o di codice, correggi e rilancia con `POST /runs` e `"force": true` per lo stesso `slot`. Insieme arriva quasi sempre anche "Errori del servizio", perché una run fallita risponde 500 a Cloud Tasks.

### Run saltate
- **Cosa significa:** più di 2 `run.skipped` (`reason=max_wait`) in un'ora. Le run aspettano più di 15 minuti in coda: una run precedente è bloccata o dura troppo.
- **Come verificare:** in Firestore cerca le run `running` con `lock_expires_at` nel futuro. In Cloud Tasks → `etl-main` guarda i task in attesa e i tentativi.
- **Cosa fare:** se una run è appesa, il lucchetto scade da solo dopo 25 minuti e la coda riparte. Se succede spesso, guarda "Run lenta" e la durata delle run. Le run saltate si rilanciano con `force`, se servono.

### Run lenta
- **Cosa significa:** la durata p95 delle run completate supera i 15 minuti in un'ora. Il limite di Cloud Run e del task è 20 minuti.
- **Come verificare:** metrica `logging.googleapis.com/user/etl/run_duration` in Metrics Explorer; nei log, `duration_ms` degli eventi `run.completed`.
- **Cosa fare:** capisci quale fase rallenta (righe con `stage` della run). Se è il volume dei dati, serve dividere il lavoro: è una decisione da prendere con un'issue.

### Nessuna run riuscita
- **Cosa significa:** nessun `run.completed` per 60 minuti. Copre i guasti che non producono errori: Scheduler in pausa, servizio rotto, permessi persi.
- **Come verificare:** Cloud Scheduler → `egm-mini-etl-schedule`: stato (attivo o in pausa) e ultimi tentativi. Poi i log del servizio: arrivano le `POST /runs`? Ci sono `run.duplicate` o errori?
- **Cosa fare:** se lo Scheduler è in pausa, `gcloud scheduler jobs resume egm-mini-etl-schedule --location europe-west1`. Se il servizio risponde 403, controlla `roles/run.invoker` dei service account dello Scheduler e dei task. Gli slot persi si rilanciano con `POST /runs` e `slot`.

### Coda che cresce
- **Cosa significa:** più di 2 task in `etl-main` per 30 minuti: i lanci arrivano più in fretta di quanto le run finiscano.
- **Come verificare:** Cloud Tasks → `etl-main`: task in attesa, tentativi, ultimo errore.
- **Cosa fare:** se una run è appesa, vedi "Run saltate". Se la coda è in pausa, `gcloud tasks queues resume etl-main --location europe-west1`. I task in eccesso diventano `skipped` da soli dopo `MAX_WAIT`.

### Errori del servizio
- **Cosa significa:** risposte 5xx di Cloud Run in 15 minuti.
- **Come verificare:** se è arrivato anche "Run fallita", parti da quello: `/tasks` risponde 500 apposta perché Cloud Tasks ritenti. Altrimenti Cloud Run → `egm-mini-etl-api` → Log, filtro `severity>=ERROR`, ed Error Reporting.
- **Cosa fare:** se l'errore è comparso dopo un deploy, torna alla revisione precedente (Cloud Run → Revisioni → Gestisci traffico) e apri un'issue.

### Scheduler
- **Cosa significa:** lo Scheduler non riesce a chiamare `POST /runs` (log `AttemptFinished` con `severity>=ERROR`). Al massimo un'email all'ora.
- **Come verificare:** Cloud Scheduler → `egm-mini-etl-schedule` → Log: il campo `status` dice il motivo (per esempio `PERMISSION_DENIED`, `UNAVAILABLE`).
- **Cosa fare:** `PERMISSION_DENIED` → manca `roles/run.invoker` al service account dello Scheduler (`terraform plan` lo mostra). `UNAVAILABLE` o 5xx → vedi "Errori del servizio". Lo slot perso si rilancia con `POST /runs` e `slot`.

### Budget
Spesa oltre una soglia del budget (50, 90, 100% di 10 €/mese, creato dalla console, #9). Verifica in Fatturazione → Report, filtrando per servizio.

## Contribuire

0. **Changelog:** ogni PR che cambia un comportamento aggiunge una riga in [`CHANGELOG.md`](CHANGELOG.md), sezione "Non rilasciato".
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
