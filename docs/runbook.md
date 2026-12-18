# Runbook

[← README](../README.md)

È arrivata un'email di alert? Cerca qui il nome dell'alert.

| Alert | In breve |
|---|---|
| [Run fallita](#run-fallita) | Una run è andata in errore |
| [Run saltate](#run-saltate) | Le run aspettano troppo in coda |
| [Run lenta](#run-lenta) | Le run si avvicinano al limite di 20 minuti |
| [Nessuna run riuscita](#nessuna-run-riuscita) | Da un'ora non finisce nessuna run |
| [Coda che cresce](#coda-che-cresce) | I task si accumulano |
| [Errori del servizio](#errori-del-servizio) | Cloud Run risponde 5xx |
| [Scheduler](#scheduler) | Lo Scheduler non riesce a chiamare il servizio |
| [Copia del monitoraggio ferma](#copia-del-monitoraggio-ferma) | L'app di monitoraggio non riceve dati nuovi |
| [Budget](#budget) | Spesa oltre una soglia |

Gli alert sono in `infra/terraform/monitoring.tf` (ADR 0004) e ogni email ha il link alla sua sezione: **se cambi un titolo, il link si rompe**. Gli alert arrivano all'indirizzo di `TF_VAR_alert_email` (mai nei file versionati). Le soglie sono nella variabile `alert_thresholds`.

Ogni alert manda due email: "Alert firing" quando scatta e "Alert recovered" quando la condizione non è più vera. Per esempio, se nei 15 minuti successivi non ci sono altre run fallite, "Run fallita" si chiude da solo. Se arriva "recovered" e il dato in Firestore è a posto, non c'è altro da fare.

Query di partenza in Esplora log, per tutte le sottosezioni:

```
resource.type="cloud_run_revision"
resource.labels.service_name="egm-mini-etl-api"
jsonPayload.event:"run."
```

## Run fallita
- **Cosa significa:** almeno un `run.failed` in 15 minuti. La run è `failed` in Firestore e Cloud Tasks la ritenta fino a 3 volte.
- **Come verificare:** Error Reporting mostra l'errore raggruppato con lo stack trace. Nei log filtra per `jsonPayload.run_key="<run_key>"`. In Firestore, `runs/<run_key>` ha `error` e `attempts`.
- **Prima di tutto** guarda la tabella "Problemi" della dashboard: se è ✅, si è già risolta da sola. Se è un caricamento (`…-load`), [ci riprova `recupero`](flussi.md#se-qualcosa-va-storto) ogni mezz'ora.
- **Cosa fare:** se l'errore è transitorio (rete, servizio esterno) e un ritentativo ha poi dato `run.completed`, non serve niente. Se è un errore di dati o di codice, correggi e rilancia con `POST /runs` e `"force": true` per lo stesso `slot`. Insieme arriva quasi sempre anche "Errori del servizio", perché una run fallita risponde 500 a Cloud Tasks.

## Run saltate
- **Cosa significa:** più di 2 `run.skipped` (`reason=max_wait`) in un'ora. Le run aspettano più di 15 minuti in coda: una run precedente è bloccata o dura troppo.
- **Come verificare:** in Firestore cerca le run `running` con `lock_expires_at` nel futuro. In Cloud Tasks → code `etl-*` guarda i task in attesa e i tentativi.
- **Cosa fare:** se una run è appesa, il lucchetto scade da solo dopo 25 minuti e la coda riparte. Se succede spesso, guarda "Run lenta" e la durata delle run. Le run saltate si rilanciano con `force`, se servono.

## Run lenta
- **Cosa significa:** la durata p95 delle run completate supera i 15 minuti in un'ora. Il limite di Cloud Run e del task è 20 minuti.
- **Come verificare:** metrica `logging.googleapis.com/user/etl/run_duration` in Metrics Explorer; nei log, `duration_ms` degli eventi `run.completed`.
- **Cosa fare:** capisci quale fase rallenta (righe con `stage` della run). Se è il volume dei dati, serve dividere il lavoro: è una decisione da prendere con un'issue.

## Nessuna run riuscita
- **Cosa significa:** nessun `run.completed` per 60 minuti. `recupero` gira ogni mezz'ora, anche di notte: se manca anche lui, è fermo tutto. Copre i guasti che non producono errori: Scheduler in pausa, servizio rotto, permessi persi.
- **Come verificare:** Cloud Scheduler → job `etl-*`: stato (attivo o in pausa) e ultimi tentativi. Poi i log del servizio: arrivano le `POST /runs`? Ci sono `run.duplicate` o errori?
- **Cosa fare:** se lo Scheduler è in pausa, `gcloud scheduler jobs resume etl-<flusso> --location europe-west1`. Se il servizio risponde 403, controlla `roles/run.invoker` dei service account dello Scheduler e dei task. Gli slot persi si rilanciano con `POST /runs` e `slot`.
- **Se le run sono ripartite ma l'incidente resta aperto** (è successo dopo un fermo di alcuni giorni dell'account GCP): controlla che `run.completed` arrivi di nuovo, poi chiudilo a mano da Monitoring → Alerting → incidente → *Close incident*. Se si riapre con le run che riescono, il problema è vero.

## Coda che cresce
- **Cosa significa:** più di 2 task in una coda `etl-*` per 30 minuti: i lanci arrivano più in fretta di quanto le run finiscano.
- **Come verificare:** Cloud Tasks → code `etl-*`: task in attesa, tentativi, ultimo errore.
- **Cosa fare:** se una run è appesa, vedi "Run saltate". Se la coda è in pausa, `gcloud tasks queues resume etl-<flusso> --location europe-west1`. I task in eccesso diventano `skipped` da soli dopo `MAX_WAIT`.

## Errori del servizio
- **Cosa significa:** risposte 5xx di Cloud Run in 15 minuti.
- **Come verificare:** se è arrivato anche "Run fallita", parti da quello: `/tasks` risponde 500 apposta perché Cloud Tasks ritenti. Altrimenti Cloud Run → `egm-mini-etl-api` → Log, filtro `severity>=ERROR`, ed Error Reporting.
- **Se il Deploy è rosso alla prova finale con un 503 di `/health`:** il dettaglio nei log del passo o del servizio. "Archivio dei file non scrivibile" vuol dire che manca l'accesso al bucket `<PROJECT_ID>-files`.
- **Cosa fare:** se l'errore è comparso dopo un deploy, torna alla revisione precedente (Cloud Run → Revisioni → Gestisci traffico) e apri un'issue.

## Scheduler
- **Cosa significa:** lo Scheduler non riesce a chiamare `POST /runs` (log `AttemptFinished` con `severity>=ERROR`). Al massimo un'email all'ora.
- **Come verificare:** Cloud Scheduler → job `etl-*` → Log: il campo `status` dice il motivo (per esempio `PERMISSION_DENIED`, `UNAVAILABLE`).
- **Cosa fare:** `PERMISSION_DENIED` → manca `roles/run.invoker` al service account dello Scheduler (`terraform plan` lo mostra). `UNAVAILABLE` o 5xx → vedi "Errori del servizio". Lo slot perso si rilancia con `POST /runs` e `slot`.

## Copia del monitoraggio ferma
- **Cosa significa:** da 30 minuti nessun giro riuscito del job `egm-mini-etl-monitoraggio`, che copia il monitoraggio su Supabase ([Monitoraggio su Supabase](monitoraggio-supabase.md), ADR 0006). Le run non ne risentono: manca solo l'aggiornamento dell'app.
- **Come verificare:** Cloud Run → Job → `egm-mini-etl-monitoraggio` → Esecuzioni e Log: gli eventi `monitoraggio.fonte` dicono quale fonte fallisce. Su Supabase, `select * from monitoraggio.sincronizzazioni;` ha `ultimo_errore` per fonte.
- **Cosa fare:** errore di connessione o password → Supabase in pausa (piano gratuito: riattivalo dalla dashboard) o secret `monitoraggio-database-url` sbagliato (ricaricalo con `tools/save_database_url.py`). `PERMISSION_DENIED` → permessi dell'account `egm-mini-etl-monitoraggio` (`terraform plan` lo mostra). Non serve rilanciare niente: il giro dopo riparte da dove era rimasto.

## Budget
Spesa oltre una soglia del budget (50, 90, 100% di 10 €/mese, creato dalla console, #9). Verifica in Fatturazione → Report, filtrando per servizio.

## Ripristino di Firestore
Copie giornaliere dei database `(default)` (registro delle run) e `crawler` (stato del crawler e cache, in uscita con l'[ADR 0007](adr/0007-collettore-contratto-portabilita.md)), tenute 7 giorni (`infra/terraform/copie.tf`, #66). Una copia si ripristina **solo in un database nuovo**: quello in uso non si tocca.

| Passo | Comando |
|---|---|
| 1. Trovare la copia | `gcloud firestore backups list --location=europe-west1 --project="$PROJECT_ID"` (campi `database`, `snapshotTime`, `name`) |
| 2. Ripristinarla in un database nuovo | `gcloud firestore databases restore --source-backup=<name> --destination-database=ripristino-<aaaammgg> --project="$PROJECT_ID"` |
| 3. Seguire l'avanzamento | `gcloud firestore operations list --database=ripristino-<aaaammgg> --project="$PROJECT_ID"` (`progressPercentage`) |
| 4. Leggere il registro | console → Firestore → `ripristino-<aaaammgg>` → `runs`, oppure lo script qui sotto |
| 5. Cancellare il database di prova, con il via della persona | eredita la protezione dalla cancellazione: prima `gcloud firestore databases update --database=ripristino-<aaaammgg> --no-delete-protection --project="$PROJECT_ID"`, poi `gcloud firestore databases delete --database=ripristino-<aaaammgg> --project="$PROJECT_ID"` |

```bash
uv run python -c "from google.cloud import firestore; c = firestore.Client(project='$PROJECT_ID', database='ripristino-<aaaammgg>'); print(sum(1 for _ in c.collection('runs').stream()), 'run')"
```

- **Quando serve davvero:** lo stato su Firestore si ricostruisce (ADR 0005, punto 8). Se il registro è rovinato, si ripristina la copia in un database nuovo, si confronta e si riportano i documenti che servono; l'app legge sempre `(default)`.
- **Costo:** 0,20 $ per GiB ripristinato; i database di oggi pesano pochi MB.
- **Prova fatta:** 13 dic 2026, prima copia di `(default)` (fatta alle 07:35 UTC) ripristinata in `ripristino-20261213` in circa 14 minuti; lette 533 run, cioè le 539 del database in uso meno le 6 accodate dopo la copia; database di prova cancellato subito dopo (#66). Un ripristino richiede quindi circa un quarto d’ora.
