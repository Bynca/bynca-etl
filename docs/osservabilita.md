# Osservabilità

[← README](../README.md)

## Dashboard

È il primo posto dove guardare. Il link lo stampa Terraform:

```bash
terraform -chdir=infra/terraform output dashboard_url
```

**Va tutto bene se** nella tabella "I flussi sorvegliati" sono tutti ✅ e non ci sono alert aperti.

**Per guardare un flusso solo**, sceglilo nel menu **flusso**, in alto. Vale per numeri, tabelle e grafici delle run; non per Scheduler, richieste e log, che restano complessivi.

Nella tabella "Problemi":

- ✅ **risolta da sola:** c'è stato un guasto, ma un ritentativo è riuscito. Non serve fare niente.
- ❌ **da guardare:** nessun ritentativo è ancora riuscito. Il motivo è scritto accanto; cosa fare è nel [runbook](runbook.md).

| Riga | Cosa mostra |
|---|---|
| Numeri delle ultime 24 ore | Run riuscite, tentativi falliti, run saltate, durata p95, task in coda |
| I flussi sorvegliati | Uno per riga: orario, stato, ultima run, ultimo caricamento |
| Run | Run per esito e tabella "Ultime run": ora, flusso, esito, durata, `run_key` |
| Durata | Media e p95, e tabella "Run più lente" |
| Problemi | Una riga per guasto, con il motivo e se si è risolto da solo, e alert aperti |
| Traffico | Tentativi dello Scheduler per codice HTTP, richieste al servizio |
| Dettaglio | Log `WARNING` e superiori |

Le ore sono italiane. Fanno eccezione la `run_key` e le email di alert di Google, che sono in UTC.

> **I riquadri sono vuoti?** Guarda il periodo in alto a destra: deve essere "Ultimo giorno", non un intervallo fisso.

- Le tabelle sono query SQL di Log Analytics: contengono i log dal 2026-12-10 alle 16:52 UTC in poi.
- La dashboard è in `infra/terraform/dashboard.json.tftpl`. Le modifiche fatte dalla pagina si salvano da sole, ma si perdono al primo `apply`: per tenerle vanno riportate nel file.

## Dashboard dei costi

Quanto si spende e per che cosa, in euro:

```bash
terraform -chdir=infra/terraform output dashboard_costi_url
```

- È una **stima** senza IVA: i consumi misurati da Google per i prezzi di listino, oltre le quote gratuite. Il conto ufficiale resta la fatturazione, che arriva in ritardo.
- **Non comprende** Crawl4AI, Supabase, le chiavi di AI Studio e l'archivio delle immagini.
- Prezzi e cambio sono in una tabella sola, in `infra/terraform/costi.tf`. Se "Token senza prezzo" non è 0, si sta usando un modello che lì manca: il totale è più basso del vero.

## Log

Log JSON su stdout, uno per riga, con il campo `severity` letto da Cloud Logging ([ADR 0004](adr/0004-osservabilita-monitoraggio.md)).

- **Contesto della run:** quando un task prende il lucchetto, ogni riga emessa durante la run, anche dalla logica di business, riporta `run_key`, `correlation_id`, `flow` e `task_type` senza passarli a mano (`etl.logging.log_context`).
- **Trace:** il campo `logging.googleapis.com/trace` viene dall'header `X-Cloud-Trace-Context`, quindi in Esplora log le righe di una richiesta si raggruppano.
- **Errori:** lo stack trace sta nel campo `exception`, che Error Reporting riconosce.

### Eventi del ciclo di vita

Campo `event`:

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

Ogni evento `run.*` porta anche `origine` (`etl`, o `collettore` quando sarà collegato) e `comando` (oggi il flusso): li aggiunge il formattatore dei log, non si passano a mano. Servono al curator di `bynca-controllo` per aprire la PR nel repo giusto (ADR 0008, #95). Gli eventi delle raccolte del collettore portano anche `versione_collettore`, la versione installata (ADR 0009).

`completed`, `failed` e `skipped` corrispondono sempre allo stato in Firestore. `run.duplicate` e `run.manual` restano fuori da metriche e alert.

### Query pronte

In Cloud Logging → Esplora log:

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

## Cronistoria delle run

Firestore tiene **l'ultimo stato** di ogni run e decide (una run per orario, lucchetto, recupero). La **storia** di ogni run e di ogni tentativo sta nel bucket di log `cronistoria-run`: gli eventi `run.*`, tenuti 10 anni (`infra/terraform/cronistoria.tf`, #71).

| Dove | Come |
|---|---|
| Dashboard `EGM Mini ETL` | tabella "Cronistoria", un tentativo per riga, filtrabile per flusso |
| SQL | Cloud Logging → Log Analytics, vista `cronistoria-run/_AllLogs` (esempi sotto) |
| BigQuery | il dataset collegato `cronistoria_run` c'è, ma con un account personale lo blocca la regola dell'organizzazione sulla condivisione per dominio |
| Prima del 2026-12-12 | solo nei log normali, per 30 giorni |
| Costo | pochi KB al giorno: dentro le quote gratuite, centesimi in un anno. Per questo non è nella dashboard dei costi |

Le run di un giorno, in Log Analytics:

```sql
SELECT FORMAT_TIMESTAMP('%H:%M', timestamp, 'Europe/Rome') AS ora,
  JSON_VALUE(json_payload.flow) AS flusso, JSON_VALUE(json_payload.event) AS evento,
  JSON_VALUE(json_payload.run_key) AS run_key
FROM `<PROJECT_ID>.europe-west1.cronistoria-run._AllLogs`
WHERE DATE(timestamp, 'Europe/Rome') = '2026-12-12'
ORDER BY timestamp
```

Gli errori di un mese, per flusso e motivo:

```sql
SELECT JSON_VALUE(json_payload.flow) AS flusso,
  COALESCE(JSON_VALUE(json_payload.error_type), JSON_VALUE(json_payload.reason)) AS motivo, COUNT(*) AS volte
FROM `<PROJECT_ID>.europe-west1.cronistoria-run._AllLogs`
WHERE JSON_VALUE(json_payload.event) = 'run.failed'
  AND timestamp >= TIMESTAMP('2026-12-01', 'Europe/Rome') AND timestamp < TIMESTAMP('2027-01-01', 'Europe/Rome')
GROUP BY 1, 2 ORDER BY volte DESC
```

## App di monitoraggio su Supabase

Il quadro delle run anche senza login su GCP: ogni 10 minuti un job copia eventi, stato delle run, flussi, costi, stabilità e alert su un Supabase dedicato, da cui legge l'app ([ADR 0006](adr/0006-monitoraggio-su-supabase.md)). Tabelle, viste e come accenderlo: [Monitoraggio su Supabase](monitoraggio-supabase.md). Il job conta nella voce "Cloud Run" della dashboard dei costi.

Dagli stessi dati legge [`bynca-controllo`](https://github.com/Bynca/bynca-controllo) (privato, [ADR 0008](adr/0008-controllo-e-curator.md)): una dashboard che gira solo sul tuo computer e il curator, che raggruppa i problemi ricorrenti e propone ADR di ottimizzazione in PR in bozza.

## Altri posti dove guardare

Sostituisci `<PROJECT_ID>`.

| Cosa | Dove nella console |
|---|---|
| Esecuzioni dello Scheduler ed esito | Cloud Scheduler → job `etl-*` → Log |
| Ultimo stato di una run, tentativi, errore | Firestore → database `(default)` → collezione `runs` |
| Cache delle risposte dei modelli (in uscita, [ADR 0007](adr/0007-collettore-contratto-portabilita.md)) | Firestore → database `crawler` |
| Copie giornaliere di Firestore (7 giorni) | console Firestore, sezione dei backup; ripristino: `docs/runbook.md` |
| Task in attesa e tentativi | Cloud Tasks → `europe-west1` → code `etl-*` |
| Richieste, 5xx, latenza, istanze | Cloud Run → `egm-mini-etl-api` → Metriche |
| Eventi delle run | Esplora log, query `resource.type="cloud_run_revision"` e `jsonPayload.event:*` |
| Errori raggruppati con lo stack trace | Error Reporting |
| Alert aperti e storico degli incidenti | Monitoring → Alerting |
| Metriche delle run (`etl/run_count`, `etl/run_duration`) | Monitoring → Metrics Explorer, metriche `logging/user/etl/*` |

Per esempio: `https://console.cloud.google.com/firestore/databases/-default-/data/panel/runs?project=<PROJECT_ID>`.

## Chiedere a Claude

L'MCP `gcp-observability` (in `.mcp.json`) e le skill `cloud-logging-query-generation` e `cloud-monitoring-alert-configuration` permettono di chiedere in linguaggio naturale, per esempio "mostrami gli errori dell'ultima ora".
