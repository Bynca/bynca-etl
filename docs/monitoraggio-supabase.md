# Monitoraggio su Supabase

[← README](../README.md) · [Osservabilità](osservabilita.md) · [ADR 0006](adr/0006-monitoraggio-su-supabase.md)

Le run si possono guardare anche da un'**app di monitoraggio** che legge un progetto Supabase dedicato, senza login su GCP. Ogni 10 minuti un Cloud Run job, `egm-mini-etl-monitoraggio`, copia su Supabase quello che le dashboard di GCP mostrano. Le run non sanno niente di questa copia: se Supabase è giù, le run vanno avanti e il giro dopo recupera.

Per il troubleshooting restano le dashboard e i log di GCP ([Osservabilità](osservabilita.md)): l'app dà il quadro, non il dettaglio.

## Per chi sviluppa l'app

**Si leggono le viste**, con un utente autenticato dell'app. Le tabelle si possono leggere, ma possono cambiare; `anon` non vede niente.

| Vista | Cosa mostra |
|---|---|
| `monitoraggio.aggiornamento` | `dati_aggiornati_alle`: da mostrare come «dati aggiornati alle hh:mm». `fonti_in_errore`: se è più di 0, una parte dei dati è ferma |
| `monitoraggio.stato_flussi` | Un flusso attivo per riga: orario, ultima run e suo stato, ultima riuscita, ultimo caricamento (`<flusso>-load`) |
| `monitoraggio.ultime_24_ore` | Le run delle ultime 24 ore |
| `monitoraggio.problemi` | Run degli ultimi 7 giorni fallite, saltate o riuscite al secondo tentativo. `esito`: «risolta da sola» o «da guardare» |
| `monitoraggio.costi_30_giorni` | Euro stimati negli ultimi 30 giorni, per voce, all'ultimo giorno copiato |

| Tabella | Una riga per | Campi |
|---|---|---|
| `eventi` | evento `run.*` della cronistoria | `ora`, `run_key`, `flusso`, `evento`, `tentativo`, `durata_ms`, `error_type`, `motivo`, `origine`, `comando` (vuoti negli eventi prima del 18/12/2026) |
| `run` | run, con l'ultimo stato | `flusso`, `slot`, `stato`, `tentativi`, `in_coda`, `iniziata`, `finita`, `durata_ms`, `ultimo_errore` |
| `flussi` | flusso, anche quelli tolti (`attivo` falso) | `orario` (cron, ora italiana), `descrizione`, `attivo` |
| `costi_giorno` | giorno italiano e voce | `euro_30_giorni`: la stima della [dashboard dei costi](osservabilita.md#dashboard-dei-costi) quel giorno, cioè la spesa dei 30 giorni prima |
| `stabilita_ora` | ora intera e misura | `5xx`, `errori_scheduler`, `task_in_coda_max`, `durata_p95_ms` |
| `incidenti` | alert di Cloud Monitoring | `alert`, `gravita`, `aperto`, `chiuso`, `stato` (`OPEN`, `CLOSED`), `runbook` |
| `sincronizzazioni` | fonte della copia | `punto`, `ultimo_giro_riuscito`, `ultimo_errore` |

Gli eventi e gli stati sono quelli di [Osservabilità](osservabilita.md#eventi-del-ciclo-di-vita). Gli orari sono in UTC (`timestamptz`): l'app li mostra in ora italiana.

**Ritardo:** al massimo circa 10 minuti, più qualche minuto per le metriche. Un guasto urgente arriva comunque per email.

**Cosa non c'è:** stack trace e testo integrale dei log (i messaggi sono tagliati a 200 caratteri), i dati raccolti dall'ETL, il dettaglio delle richieste. Si tengono 13 mesi; lo storico completo resta in `cronistoria-run` per 10 anni.

## Accenderlo (la persona, una volta)

**Accesa dal 18 dicembre 2026.** Oggi la copia scrive nello schema `monitoraggio` del Supabase di laboratorio (`mini-etl`), non in un progetto dedicato: scelta provvisoria, gli utenti con login di quel progetto vedono anche il monitoraggio. Per spostarla basta rifare i passi 1-5 sul progetto nuovo.

| Passo | Come |
|---|---|
| 1. Progetto Supabase nuovo | Nella tua organizzazione, regione UE, piano gratuito. Non quello della webapp |
| 2. Schema | SQL Editor → incolla ed esegui [`db/monitoraggio.sql`](../db/monitoraggio.sql) |
| 2b. Schema creato prima del 18/12/2026 | SQL Editor → esegui [`db/monitoraggio-0095.sql`](../db/monitoraggio-0095.sql), prima del rilascio che lo richiede (#95) |
| 3. Password del ruolo che scrive | SQL Editor: `alter role monitoraggio_scrittore with password '...';` con una password generata, senza salvarla altrove |
| 4. Esporre lo schema all'app | Project Settings → Data API → Exposed schemas: aggiungi `monitoraggio` |
| 5. Secret | Connect → Session pooler: copia l'indirizzo, cambia `postgres.` in `monitoraggio_scrittore.` e lancia `uv run python tools/save_database_url.py '<indirizzo>' monitoraggio-database-url` (chiede la password in una finestra) |
| 6. Accendere | In una PR: `monitoraggio_attivo = true` in `infra/terraform/terraform.tfvars`. Dopo il merge il Deploy crea job, Scheduler e alert |
| 7. Verificare | Dopo 10-20 minuti `select * from monitoraggio.sincronizzazioni;` mostra un giro riuscito per ogni fonte |

Per spegnerlo: `monitoraggio_attivo = false`. Le run non ne risentono e tutto si ricostruisce da GCP, nei limiti della conservazione dei log e delle metriche. Se la copia si ferma arriva l'alert [Copia del monitoraggio ferma](runbook.md#copia-del-monitoraggio-ferma).

## Come funziona

| Fonte | Da dove | Come riparte dopo un guasto |
|---|---|---|
| `eventi` | bucket di log `cronistoria-run` (Logging API) | dall'ora dell'ultimo evento copiato, meno 10 minuti per i log in ritardo |
| `run` | Firestore `runs/{run_key}` | solo le run con eventi copiati dopo l'ultimo giro riuscito |
| `flussi` | `infra/terraform/flussi.tf`, passato al job da Terraform | tutto, a ogni giro |
| `costi` | le formule di `infra/terraform/costi.tf` (PromQL) | il giorno di oggi, a ogni giro |
| `stabilita` | metriche di Cloud Run, Tasks, Scheduler (PromQL, `monitoraggio.tf`) | rifà le ultime 3 ore, o da dove si era fermato |
| `incidenti` | Cloud Monitoring, alert aperti e chiusi | quelli aperti e quelli chiusi dall'ultimo giro |

- Ogni fonte scrive in una transazione, insieme al suo punto in `sincronizzazioni`: un giro ripetuto non duplica righe, un giro fallito lo recupera il successivo.
- Una fonte che fallisce non ferma le altre; il giro esce con errore e, dopo 30 minuti senza giri riusciti, scatta l'alert.
- Codice in `src/etl/monitoraggio/`, test in `tests/test_monitoraggio.py`. Se cambi un evento `run.*`, una formula dei costi o una metrica, controlla anche qui.
