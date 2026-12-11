# ADR 0001 · Lancio, serializzazione ed esecuzione delle run su GCP

- **Stato:** accettato il 2026-12-07, approvazione su [#1](https://github.com/Bynca/bynca-etl/issues/1)
- **Data:** 2026-12-06
- **Modifica del 2026-12-09:** tutte le risorse passano da `europe-west8` (Milano) a `europe-west1` (Belgio). Al primo `apply`, Cloud Tasks ha risposto che `europe-west8` non è una regione valida. Scelta della persona: una sola regione per tutto, invece della coda in un'altra regione.
- **Modifica del 2026-12-11:** ritirato il flusso storico per `docker compose` (`POST /jobs`, i worker su Redis, lo store SQLite). Su GCP non lo usava nessuno e in locale `POST /runs` fa già tutto in memoria. Via della persona nella sessione dell'11 dicembre.
- **Issue:** #1 (decisione), #2 (implementazione)

## Contesto

Su Cloud Run (`infra/terraform/main.tf`) il servizio `egm-mini-etl-api` gira con `QUEUE_BACKEND=memory`, `STORE_BACKEND=sqlite` e `SQLITE_PATH=/tmp/egm_mini_etl.db`. Ne derivano due problemi:

1. **Nessun worker su GCP.** I worker extract, transform e load (`src/etl/workers/cli.py`) girano solo in `docker-compose.yml`. Su Cloud Run c'è solo l'API: `POST /jobs` risponde `202`, mette il comando in una coda in memoria e nessuno lo consuma. Il job resta `queued` per sempre (verificato il 2026-12-06).
2. **Dati effimeri.** La coda in memoria e SQLite in `/tmp` vivono dentro l'istanza. Quando Cloud Run la spegne (scale to zero, nuova revisione) si perdono job, stato e record.

### Il carico reale (chiarito il 2026-12-06)

- **Una run è un'esecuzione dello script ETL con una sua configurazione di lancio.** Ha un id univoco (correlation id), ma produce output di forme diverse: non esiste una chiave unica a cui legare l'idempotenza dell'output.
- **Durata:** qualche minuto, circa 5.
- **Frequenza:** ogni 15 minuti (96 run al giorno).
- **Le run di uno stesso flusso condividono il contesto funzionale:** due run dello stesso flusso non devono mai girare in parallelo, né per due lanci contemporanei né perché una run lunga sconfina nello slot successivo.
- **Evoluzione prevista:** si parte con **un task monolitico**, poi si modularizza in:
  - un aggiornamento giornaliero dell'elenco delle società;
  - ogni 15 minuti, N task per gli altri dati di ogni società (comunicati, news, campi restanti).
- **Un solo servizio REST**, chiamato con parametri diversi: al suo interno una facade instrada verso il task giusto. Le fonti possono coincidere.

### Vincoli

- Il servizio Cloud Run è privato: lo invoca solo chi ha `roles/run.invoker` e un token OIDC.
- I test (`uv run pytest -v`) e `docker compose up` devono restare eseguibili in locale senza servizi GCP.
- Costo il più vicino possibile a zero quando il sistema è fermo.

## Decisione

### 1. Due livelli di idempotenza, con proprietari diversi

| Livello | Proprietario | Cosa garantisce |
|---|---|---|
| **Lancio** | Piattaforma: Scheduler, Cloud Tasks, registro delle run | Una configurazione in uno slot di tempo produce **una sola run**. Niente doppioni da retry, niente run parallele nello stesso flusso |
| **Load** | Logica di business | Idempotenza delle scritture, con chiavi proprie e forse una coda. Si decide in un ADR successivo, quando si progetta la load |

**Il contratto tra i due livelli:** la piattaforma passa al task due valori.
- `run_key`: deterministico, uguale a ogni ritentativo della stessa run. La logica di business può derivarne le proprie chiavi di idempotenza, per esempio `run_key + id_record`.
- `correlation_id`: casuale per ogni tentativo, serve solo per legare i log.

### 2. Chiave della run

`run_key = flusso + slot programmato`

- **Slot programmato:** viene dall'header `X-CloudScheduler-ScheduleTime`. Lo Scheduler lo invia sui target HTTP con cron unix e **non cambia tra un retry e l'altro** (documentazione verificata il 2026-12-06).
- **L'header non è autenticato:** chiunque può impostarlo. Lo accettiamo solo perché il servizio è privato (OIDC + `roles/run.invoker`).
- **Lancio manuale (`force`):** lo slot è quello passato esplicitamente nella richiesta.

### 3. Serializzazione con Cloud Tasks: una coda per flusso, un task alla volta

```
Cloud Scheduler ──OIDC──► POST /runs                      (calcola run_key, registra, accoda)
                              │ crea task (nome derivato da run_key)
                              ▼
                   [coda Cloud Tasks del flusso, maxConcurrentDispatches = 1]
                              │ OIDC
                              ▼
                   POST /tasks/{tipo}  ──► facade ──► logica di business
                              │
                              ▼
                   Firestore runs/{run_key}  (lucchetto, stato, storico)
```

- **Una coda per flusso con `maxConcurrentDispatches = 1`.** La coda smette di inviare finché il task in corso non risponde, quindi i lanci si **mettono in fila** invece di sovrapporsi.
- **Flussi paralleli vuol dire code diverse.** Si parte con una coda sola (task monolitico).
- **Timeout di attesa, gestito dall'app.** All'avvio il task confronta lo slot programmato con l'ora attuale. Se è passato più di `MAX_WAIT` (proposta: 15 minuti, cioè uno slot), marca la run `skipped`, lo scrive nel log e risponde `2xx`. Non si usa la scadenza della coda, perché non lascia traccia.
- **`force`:** rilancia una run già `completed` (stessa `run_key`, segnata come forzata nel registro). **Passa comunque dalla coda:** forzare non vuol dire mai girare in parallelo. Possono usarlo solo chiamanti autenticati con `roles/run.invoker`.

### 4. Registro delle run su Firestore: il lucchetto

La coda serializza, ma da sola non basta, per due motivi verificati nella documentazione di Cloud Tasks:

- **La consegna è "almeno una volta":** lo stesso task può arrivare due volte.
- **Allo scadere del `dispatchDeadline`** Cloud Tasks smette di aspettare la risposta e ritenta, **ma il worker può continuare a girare**. Senza lucchetto, il vecchio tentativo e il nuovo girerebbero in parallelo.

Per questo, all'avvio ogni task esegue una transazione su `runs/{run_key}`:

| Stato trovato | Cosa fa il task |
|---|---|
| Nessuno, oppure `failed`, oppure lucchetto scaduto | Prende il lucchetto (con scadenza) e parte |
| `running` con lucchetto valido | Esce come duplicato, senza toccare lo stato |
| `completed` senza `force` | Esce come duplicato |
| `completed` con `force` | Prende il lucchetto e riparte, registra `forced=true` |

Le transizioni di stato sono monotone: una run `completed` non torna `running`, salvo con `force`. Il documento registra anche slot, tentativi, correlation id, durata ed esito, ed è la base dello storico per la dashboard (#5).

**Parametri iniziali:**
- `dispatchDeadline`: 20 minuti, ben sopra la durata reale (~5 minuti) e sotto il massimo di 30 minuti per i task HTTP;
- timeout della richiesta Cloud Run: allineato a 20 minuti;
- scadenza del lucchetto: 25 minuti, cioè più del `dispatchDeadline`.

### 5. Evoluzione: dal task monolitico ai task modulari

| Fase | Code | Note |
|---|---|---|
| **1 · Monolitico** | `etl-main` (1 alla volta) | Un task, `POST /tasks/main` |
| **2 · Modulare** | `etl-societa` (1 alla volta, giornaliera) + una o più code per i dati delle società | Il task giornaliero aggiorna l'elenco. Lo Scheduler ogni 15 minuti accoda N task, uno per società, con chiave `run_key/<società>/<tipo>` |

**Da decidere nella fase 2** (fuori da questo ADR):
- Cloud Tasks limita la concorrenza per coda, non per società. Per avere "una sola run alla volta per società" con più società in parallelo servono una coda con `maxConcurrentDispatches > 1` e un lucchetto per società nel registro.
- Se le fonti coincidono, il limite di frequenza della sorgente va rispettato con `maxDispatchesPerSecond` sulla coda.

### Opzioni considerate e scartate

| Opzione | Perché no |
|---|---|
| **Pub/Sub push** (la proposta precedente di questo ADR) | Non limita la concorrenza: consegna appena può e Cloud Run scala, quindi le run girerebbero in parallelo. La catena extract → transform → load su topic non serve più, perché la run è un'unità |
| **Pub/Sub pull + Cloud Run worker pool (1 istanza)** | Serializza e non ha limiti di durata, ma costa ~$25,50 al mese di costo fisso. Serve solo se le run superano i 30 minuti |
| **Memorystore (Redis/Valkey)** | $26,94–41,61 al mese di costo fisso, più la configurazione della VPC |
| **Cloud Run jobs avviati dallo Scheduler** | Niente serializzazione nativa tra esecuzioni; fatturazione minima di 1 minuto per istanza |

### Costi stimati

Prezzi in USD, letti il 2026-12-06 dai listini ufficiali.

| Voce | Fase 1 (96 run al giorno) | Fase 2 (esempio: 200 società × 96 slot) |
|---|---|---|
| Cloud Tasks | $0: ~9k operazioni al mese contro 1 milione gratuito; poi $0,40 per milione | ~$0,30 (~1,7 milioni di operazioni al mese) |
| Firestore (registro) | $0: ~300 scritture al giorno contro 20k gratuite | pochi dollari (decine di migliaia di scritture al giorno oltre la soglia gratuita) |
| Cloud Run | $0, dentro il free tier | da verificare quando si progetta la fase 2 |

## Conseguenze

### Sul codice (#2, da riscrivere secondo questo ADR)

- **Nuovi endpoint:**
  - `POST /runs`, chiamato dallo Scheduler: calcola `run_key`, registra la run come `queued` e crea il task;
  - `POST /tasks/{tipo}`, chiamato da Cloud Tasks: controlla `MAX_WAIT`, prende il lucchetto, chiama la facade e chiude la run.
- **Nuove porte:**
  - `RunLedgerPort` con le operazioni `claim`, `complete`, `fail`, `skip` e `get`;
  - `TaskQueuePort` con `enqueue`.
- **Adapter:**
  - per GCP: `RunLedgerFirestore` e `TaskQueueCloudTasks`;
  - per locale e test: versioni in memoria.
- **Facade dei task:** instrada per `tipo`. All'inizio c'è solo `main`, che esegue extract → transform → load nello stesso processo, riusando le funzioni di dominio in `src/etl/domain/`.
- **Cosa resta per ora:**
  - `QueuePort`, i worker `run_*` e `QueueRedis` restano per l'esecuzione locale con `docker compose`;
  - lo store dei dati di business resta `StorePort`. Dove persistere su GCP l'output della load (Firestore, Cloud SQL o GCS) è una **decisione aperta**, da prendere insieme all'idempotenza della load (vedi sezione 1).
- **Nuove dipendenze:** `google-cloud-tasks` e `google-cloud-firestore`.

### Sull'infrastruttura (#2)

- Terraform:
  - abilita le API `cloudtasks.googleapis.com` e `firestore.googleapis.com`;
  - crea il database Firestore `(default)` in europe-west1 (nel progetto TEST non ne esiste ancora uno, verificato il 2026-12-06);
  - crea la coda `etl-main` con `max_concurrent_dispatches = 1`;
  - punta lo Scheduler a `POST /runs` invece di `POST /jobs`.
- **Ruoli:**
  - il service account di runtime riceve `roles/cloudtasks.enqueuer` e `roles/datastore.user`, più `roles/iam.serviceAccountUser` sul service account che firma il token OIDC dei task;
  - il service account dei task riceve `roles/run.invoker` sul servizio.
- **Cloud Run:** timeout della richiesta a 20 minuti.

### In locale e nei test

- Le versioni in memoria di `RunLedgerPort` e `TaskQueuePort` permettono di testare senza GCP: lancio duplicato, sovrapposizione, `MAX_WAIT`, `force`, lucchetto scaduto.
- `docker compose up` continua a funzionare con gli adapter attuali.
- Per test di integrazione facoltativi c'è l'emulatore Firestore (`gcloud emulators firestore`). Cloud Tasks non ha un emulatore ufficiale.

### Rischi

| Rischio | Mitigazione |
|---|---|
| Task duplicato o ritentato mentre il precedente gira ancora | Lucchetto con scadenza nel registro, scadenza > `dispatchDeadline` |
| Una run supera i 30 minuti (massimo per i task HTTP) | Monitorare la durata (#4). Se succede: worker pool con Pub/Sub pull (vedi le opzioni scartate) |
| L'header `X-CloudScheduler-ScheduleTime` non è autenticato | Servizio privato. Il valore serve solo per la deduplicazione, non per i permessi |
| La serializzazione blocca tutto se un task resta appeso | `dispatchDeadline`, scadenza del lucchetto e `MAX_WAIT` liberano la coda; alert sulle run `skipped` consecutive (#4) |
| Free tier condiviso a livello di account di fatturazione | Alert di budget (#9) |

## Fonti

Consultate il 2026-12-06.

- Cloud Tasks, risorsa Task (`dispatchDeadline`: massimo 30 minuti per i task HTTP; il worker può continuare dopo la cancellazione): https://cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues.tasks
- Cloud Tasks, risorsa Queue (`maxConcurrentDispatches`): https://cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues
- Cloud Tasks, prezzi: https://cloud.google.com/tasks/pricing
- Cloud Scheduler, header `X-CloudScheduler-ScheduleTime`: https://cloud.google.com/scheduler/docs/reference/rpc/google.cloud.scheduler.v1
- Firestore, prezzi: https://cloud.google.com/firestore/pricing
- Pub/Sub, prezzi: https://cloud.google.com/pubsub/pricing
- Memorystore for Valkey, prezzi: https://cloud.google.com/memorystore/docs/valkey/pricing
- Memorystore for Redis, prezzi: https://cloud.google.com/memorystore/docs/redis/pricing
- Cloud Run, prezzi: https://cloud.google.com/run/pricing

Non verificati:
- la finestra di deduplicazione dei nomi dei task Cloud Tasks (non ci contiamo: i doppioni li ferma il registro);
- i prezzi in EUR;
- i costi di Cloud Logging nella fase 2.
