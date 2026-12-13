# ADR 0006 · Monitoraggio delle run su un Supabase dedicato

- **Stato:** accettato il 2026-12-13, approvazione su [#85](https://github.com/Bynca/bynca-etl/pull/85)
- **Data:** 2026-12-13
- **Issue:** [#84](https://github.com/Bynca/bynca-etl/issues/84)
- **Rapporto con gli altri ADR:** completa l'[ADR 0004](0004-osservabilita-monitoraggio.md), che resta valido per log, metriche, alert e dashboard su GCP. Non tocca l'[ADR 0005](0005-idempotenza-load-store-dati.md): il Supabase della webapp non riceve dati di monitoraggio.

## Contesto

- Le run si guardano oggi solo da GCP: dashboard `EGM Mini ETL` e `EGM Mini ETL – Costi`, log, Firestore, cronistoria in `cronistoria-run` (ADR 0004). Serve un login su GCP.
- La persona vuole un'**app di monitoraggio** che chi sviluppa le app costruisce su un database, senza login su GCP e **senza servizi web aperti da GCP**.
- L'app deve mostrare quello che oggi mostrano le dashboard: eventi di tutte le run, stato dei flussi, costi, stabilità, alert.
- Le run non devono rallentare né dipendere da questo database.
- Per il troubleshooting restano le dashboard e i log di GCP: l'app dà il quadro, non il dettaglio.

## Opzioni

| Opzione | Come | Peso sulle run | Pezzi in più | Esito |
|---|---|---|---|---|
| **A. Copia periodica** | Un Cloud Run job, lanciato dallo Scheduler ogni 10 minuti, legge da GCP quello che è cambiato e lo scrive su Supabase | nessuno | 1 job, 1 Scheduler, 1 secret | **scelta** |
| B. Sink dei log → Pub/Sub → scrittore | Ogni evento `run.*` arriva subito su Supabase | nessuno | topic, sottoscrizione, endpoint; per costi, metriche e alert serve comunque un giro periodico | scartata: due meccanismi per un ritardo che all'app non serve |
| C. Scrittura nella run | L'ETL scrive su Supabase a fine run | sì: se Supabase è lento o giù, la run ne risente | nessuno | scartata: lega le run a un servizio esterno |

## Decisione

### 1. Dove

Un **progetto Supabase nuovo**, solo per il monitoraggio, nell'organizzazione della persona. Lo crea la persona. Non è il Supabase della webapp: il monitoraggio non pesa sul database di produzione dell'app e non ne mescola gli utenti.

### 2. Come arrivano i dati

```mermaid
flowchart LR
  S[Cloud Scheduler<br/>ogni 10 minuti] --> J[Cloud Run job<br/>copia del monitoraggio]
  J -- legge --> L[(cronistoria-run<br/>eventi run.*)]
  J -- legge --> F[(Firestore<br/>runs)]
  J -- legge --> M[Monitoring<br/>metriche, costi, incidenti]
  J -- upsert --> P[(Supabase monitoraggio<br/>schema monitoraggio)]
  P --> A[App di monitoraggio]
```

- **Un giro ogni 10 minuti.** Il job legge da ogni fonte solo quello che è cambiato dopo l'ultimo punto letto, salvato in `sincronizzazioni`.
- **Idempotente.** Ogni riga ha la sua chiave (tabella sotto): un giro ripetuto o sovrapposto non crea doppioni.
- **Recupero.** Se un giro fallisce, quello dopo riparte dall'ultimo punto letto. Le run non se ne accorgono.
- **Un job a parte, non un flusso ETL.** Non passa da Cloud Tasks né dal registro `runs`: altrimenti si osserverebbe da solo e ogni giro comparirebbe fra le run.

| Fonte | Cosa | Come si legge |
|---|---|---|
| bucket `cronistoria-run` | eventi `run.*` | Logging API, filtro sull'ora dell'ultimo giro, con un margine per i log in ritardo |
| Firestore `runs` | ultimo stato di ogni run | documenti cambiati dall'ultimo giro |
| `infra/terraform/flussi.tf` | flussi e orari | passati al job come configurazione da Terraform |
| formule di `costi.tf` | euro stimati per voce e per giorno | Monitoring API, le stesse query della dashboard dei costi |
| metriche di Cloud Run, Tasks, Scheduler | 5xx, errori dello Scheduler, task in coda, durata p95 | Monitoring API, valori orari |
| Monitoring Alerting | incidenti aperti e chiusi | API degli incidenti |

### 3. Schema `monitoraggio`

| Tabella | Chiave | Scrittura | Contenuto |
|---|---|---|---|
| `eventi` | `insert_id` del log | solo aggiunte | ora, `run_key`, flusso, evento, tentativo, durata, `error_type`, motivo |
| `run` | `run_key` | upsert | flusso, slot, stato, tentativi, ore di coda, inizio e fine, durata, ultimo errore breve |
| `flussi` | flusso | upsert | orario, descrizione, attivo |
| `costi_giorno` | giorno + voce | upsert | euro stimati, con la stessa avvertenza della dashboard dei costi |
| `stabilita_ora` | ora + misura | upsert | valore orario di ogni misura di stabilità |
| `incidenti` | id dell'incidente | upsert | alert, apertura, chiusura, stato, link al runbook |
| `sincronizzazioni` | fonte | upsert | ultimo punto letto, ultimo giro riuscito, ultimo errore |

Più **viste** per l'app (stato dei flussi, ultime 24 ore, problemi, costi a 30 giorni), create con `security_invoker`. L'app legge le viste, non le query delle dashboard. Lo schema è versionato nel repository; lo esegue la persona.

### 4. Sicurezza e dati

| Punto | Regola |
|---|---|
| Scrittura | un ruolo Postgres solo per lo schema `monitoraggio`; indirizzo e password in un secret di Secret Manager, caricato dalla persona |
| Lettura | utenti autenticati dell'app, con RLS in sola lettura; nulla aperto ad `anon` |
| Cosa esce da GCP | solo i campi delle tabelle sopra: niente stack trace, niente testo integrale dei log, messaggi d'errore tagliati |
| Permessi su GCP | il job ha un account di servizio suo, in sola lettura su log, Firestore e Monitoring |
| Conservazione | 13 mesi su Supabase; lo storico completo resta in `cronistoria-run` per 10 anni |

### 5. Sorveglianza della copia

- Un alert su GCP scatta se non c'è un giro riuscito da 30 minuti.
- L'app mostra «dati aggiornati alle hh:mm» da `sincronizzazioni`.

## Conseguenze

- **Ritardo:** i dati arrivano su Supabase al massimo circa 10 minuti dopo. Per un'app di monitoraggio basta; un guasto urgente arriva comunque per email (ADR 0004).
- **Costo su GCP:** un job dello Scheduler in più (oltre i 3 gratuiti, 0,10 $ al mese) e pochi secondi di Cloud Run per giro, dentro le quote gratuite. Le letture dalle API di Logging e Monitoring sono poche migliaia al mese: il loro prezzo va verificato sul listino durante lo sviluppo, ma a questi volumi si stima qualche centesimo al massimo.
- **Costo su Supabase:** piano gratuito; i dati sono pochi MB l'anno. Da verificare nella prova: che il progetto gratuito non vada in pausa nonostante le scritture ogni 10 minuti.
- **Due posti da tenere allineati:** se cambia un evento `run.*` o una formula dei costi, vanno aggiornati anche il job e la documentazione dello schema (regola già scritta in `CLAUDE.md` per gli eventi).
- **Le costanti dei costi restano una sola:** il job legge la stessa tabella dei prezzi di `costi.tf`, non una copia.
- **Le run non cambiano:** nessuna modifica al percorso della run.

## Come si torna indietro

- Si spengono lo Scheduler e il job con Terraform: le run non ne risentono e GCP resta com'è.
- Il progetto Supabase si può cancellare senza perdite: tutto si ricostruisce da `cronistoria-run`, Firestore e Monitoring, nei limiti della loro conservazione.
- Se servisse il tempo reale, si aggiunge la strada B per i soli eventi, senza toccare il resto.
