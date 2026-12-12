# ADR 0004 · Osservabilità e monitoraggio

- **Stato:** accettato il 2026-12-07, approvazione su [#19](https://github.com/Bynca/bynca-etl/issues/19)
- **Data:** 2026-12-07
- **Modifica del 2026-12-10:** i duplicati non sono più `run.skipped` ma un evento a parte, `run.duplicate`. Un duplicato è una richiesta scartata, non un esito: lo stato della run non cambia. Come `run.skipped` avrebbe fatto scattare l'alert "Run saltate" a ogni ritentativo e contato nella metrica run che in Firestore sono `completed`. Approvato dalla persona su #20. Il runbook passa dal README a `docs/runbook.md` e le query pronte a `docs/osservabilita.md` (#5). Aggiunti anche `run.manual` (#28) e il campo dello stack trace, verificato sulla documentazione.
- **Modifica del 2026-12-11:** cronistoria delle run (#71). Gli eventi `run.*` vanno anche in un bucket di log a parte, `cronistoria-run`, tenuto 10 anni, con Log Analytics (e un dataset BigQuery collegato, per ora non interrogabile con account personali per la regola di dominio dell'organizzazione). Firestore resta il registro che decide; il bucket è la storia. Scelto al posto di una tabella scritta dall'ETL: nessun codice in più e i dati operativi restano su GCP.
- **Issue:** #19 (decisione); #3, #20, #4, #5, #23 (implementazione)

## Contesto

- La persona non conosce bene GCP. Vuole vedere in modo comodo le run, i problemi e i log, ed **essere avvisata** senza aprire la console.
- I log JSON di `src/etl/logging.py` non avevano `severity`, quindi Cloud Logging li mostrava tutti allo stesso livello (corretto in #3, PR #15).
- Le righe non portano `run_key` né `correlation_id`: non si può chiedere "fammi vedere tutto quello che è successo nella run delle 10:15".
- Non esistono alert, dashboard, né un runbook che dica cosa fare quando qualcosa va storto.
- Con l'ADR 0001 l'unità da osservare è la **run**: `queued` → `running` → `completed`, `failed` o `skipped`, serializzata da Cloud Tasks e registrata su Firestore.
- Tutto deve essere uguale in ogni ambiente (ADR 0002): ciò che si osserva su TEST si osserva anche su PROD.

## Decisione

### 1. Log: una riga JSON per evento, con il contesto della run

**Campi di ogni riga:**

| Campo | Significato |
|---|---|
| `severity` | Livello letto da Cloud Logging (`DEBUG`…`CRITICAL`) |
| `message` | Testo leggibile |
| `event` | Nome dell'evento, quando la riga è un evento del ciclo di vita |
| `flow`, `task_type` | Flusso (per esempio `main`) e tipo di task |
| `run_key` | Chiave deterministica della run (ADR 0001) |
| `correlation_id` | Id del singolo tentativo |
| `attempt`, `duration_ms`, `error`, `reason` | Dettagli, quando servono |
| `logging.googleapis.com/trace` | Ricavato da `X-Cloud-Trace-Context`: Cloud Logging raggruppa le righe della stessa richiesta |

**Contesto automatico.** Quando un task prende il lucchetto, `run_key`, `correlation_id`, `flow` e `task_type` entrano in un `contextvars`. Ogni riga emessa durante la run li riporta, anche quelle della logica di business, senza passarli a mano.

**Eventi del ciclo di vita:**

| Evento | `severity` | Campi aggiuntivi |
|---|---|---|
| `run.queued` | INFO | `slot`, `forced` |
| `run.started` | INFO | `attempt` |
| `run.completed` | INFO | `duration_ms` |
| `run.failed` | ERROR | `error`, stack trace |
| `run.skipped` | WARNING | `reason`: `max_wait`. Solo quando la run diventa `skipped` nel registro |
| `run.duplicate` | INFO | `reason`: `already_registered` (lancio di uno slot già registrato), `running` (lucchetto valido), `closed` (run già chiusa). Lo stato non cambia |
| `run.duplicate` | WARNING | `reason`: `unknown_run` (task per una run che non è nel registro: non dovrebbe succedere) |
| `run.manual` | INFO | `reason`: l'orario futuro ricevuto dallo Scheduler. Lo slot diventa l'ora attuale (#28) |

Regola: **un evento di esito (`completed`, `failed`, `skipped`) corrisponde sempre allo stato in Firestore.** `run.duplicate` e `run.manual` non sono esiti: restano fuori da metriche e alert.

**Errori.** Le eccezioni si registrano a livello `ERROR` con lo stack trace nel formato riconosciuto da Error Reporting, così compaiono raggruppate senza configurazioni aggiuntive. Lo stack trace sta nel campo `exception`: Error Reporting lo riconosce in un `jsonPayload` insieme a `stack_trace` e `message` (verificato in #20 sulla documentazione, aggiornata il 2026-12-09).

**Mai nei log:** secret, token, header `Authorization`.

### 2. Metriche

| Metrica | Tipo | Origine |
|---|---|---|
| `etl/run_count` | Contatore, etichette `flow` ed `esito` | Metrica ricavata dai log, sugli eventi `run.completed`, `run.failed` e `run.skipped` |
| `etl/run_duration` | Distribuzione | Metrica ricavata dai log, da `duration_ms` di `run.completed` |
| Profondità della coda | Nativa | Cloud Tasks |
| Richieste per classe di risposta, latenza, istanze | Native | Cloud Run |
| Esiti dei tentativi | Nativa o dai log | Cloud Scheduler |

Niente OpenTelemetry né metriche personalizzate dall'app: le metriche ricavate dai log bastano a questo volume. Per le richieste HTTP c'è già Cloud Trace automatico di Cloud Run.

### 3. Alert via email

Canale email con l'indirizzo dalla variabile `alert_email`, passata dalla pipeline e mai versionata (ADR 0002).

| Alert | Condizione iniziale | Perché |
|---|---|---|
| Run fallita | almeno 1 `run.failed` in 15 minuti | Errore di business o tecnico da guardare |
| Run saltate | almeno 3 `run.skipped` in 1 ora | La coda è bloccata o le run durano troppo |
| Run lenta | `run_duration` p95 > 15 minuti su 1 ora | Ci si avvicina al `dispatchDeadline` (20 minuti) |
| Nessuna run riuscita | nessun `run.completed` in 60 minuti | Copre Scheduler fermo, servizio rotto, permessi persi: tutto ciò che non produce un errore |
| Coda che cresce | profondità > 2 per 30 minuti | I lanci si accumulano |
| Errori del servizio | risposte 5xx > 0 in 15 minuti | Problemi non legati a una run |
| Scheduler | tentativo fallito | Lo Scheduler non riesce a chiamare `POST /runs` |
| Budget | soglie del budget (#9) | Costi inattesi |

- Le soglie sono variabili Terraform, regolabili per ambiente (per esempio più tolleranti su TEST).
- **Ogni alert policy ha un campo `documentation`** con il link alla sua sottosezione del **runbook** nel `README.md`: cosa significa, come verificare, cosa fare. Chi riceve l'email sa subito da dove partire.

### 4. Dashboard

Una dashboard Cloud Monitoring `EGM Mini ETL` per ambiente, definita in Terraform (#5):

1. run per ora, per esito;
2. durata p50 e p95;
3. profondità della coda;
4. risposte di Cloud Run per classe e numero di istanze;
5. esiti dello Scheduler;
6. log con `severity>=WARNING`, con l'indicazione di come filtrare per `run_key`.

### 5. Come osserva la persona

| Domanda | Dove |
|---|---|
| Sta andando tutto bene? | Dashboard `EGM Mini ETL` (link nel README, per ambiente) |
| Cosa è successo nella run X? | Query pronta nel README: `jsonPayload.run_key="<run_key>"`; oppure il documento `runs/<run_key>` su Firestore |
| Quali errori ci sono? | Error Reporting, già raggruppato |
| È arrivato un alert: che faccio? | Il link nell'email porta al runbook |
| Voglio chiederlo a Claude | MCP `gcp-observability` già configurato in `.mcp.json`, con le skill `cloud-logging-query-generation` e `cloud-monitoring-alert-configuration` |

Lo **storico delle run** sta nel registro Firestore (ADR 0001). Una pagina web dello storico o un endpoint privato `GET /runs` sono un'evoluzione possibile, non necessaria ora. La dashboard dei **dati di business** dipende da dove verranno salvati (ADR 0005, #22).

### 6. Tutto in Terraform, uguale per ogni ambiente

Metriche ricavate dai log, canale email, alert policy e dashboard stanno in `infra/terraform/monitoring.tf`. Un nuovo ambiente ha gli stessi strumenti al primo `apply`, senza configurazioni a mano dalla console.

## Conseguenze

| Issue | Cosa realizza |
|---|---|
| #3 | Campo `severity` (PR #15) |
| #20 | Contesto di run nei log, eventi del ciclo di vita, campo trace, formato di Error Reporting |
| #4 | Metriche dai log, canale email, alert policy con link al runbook, Error Reporting |
| #5 | Dashboard |
| #23 | Sezioni "Osservabilità" e "Runbook" del README |

- **Gli eventi del ciclo di vita fanno parte del contratto:** metriche e alert dipendono dai nomi degli eventi e dei campi. Cambiarli vuol dire aggiornare `monitoring.tf` nella stessa PR.
- **Costo:** al volume attuale si resta nelle quote gratuite di Cloud Logging e Cloud Monitoring. Va verificato sui listini in #4, soprattutto per la fase 2 (task per società) e per le metriche ricavate dai log.

## Fonti

Riferimenti alla documentazione ufficiale: non sono stati riletti nella stesura di questo ADR e vanno verificati in implementazione (#20, #4).

- Cloud Logging, log strutturati e campi speciali (`severity`, `logging.googleapis.com/trace`): https://cloud.google.com/logging/docs/structured-logging
- Error Reporting, formato degli errori nei log: https://cloud.google.com/error-reporting/docs/formatting-error-messages
- Metriche ricavate dai log: https://cloud.google.com/logging/docs/logs-based-metrics
- Alert policy e campo `documentation`: https://cloud.google.com/monitoring/alerts/doc-variables
- Cloud Tasks, metriche: https://cloud.google.com/monitoring/api/metrics_gcp_c (sezione `cloudtasks`)
- Cloud Logging e Monitoring, prezzi: https://cloud.google.com/stackdriver/pricing

Non verificati, da controllare in #4:
- il nome della metrica nativa della profondità della coda;
- le quote gratuite delle metriche ricavate dai log.
