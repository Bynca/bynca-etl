# Changelog

Le modifiche rilevanti del progetto, dalla più recente.

Il formato segue [Keep a Changelog](https://keepachangelog.com/it-IT/1.1.0/) e le versioni seguono [SemVer](https://semver.org/lang/it/). Ogni PR che cambia un comportamento aggiunge una riga in "Non rilasciato". Al rilascio di un tag `vX.Y.Z` (#11) quella sezione prende il numero di versione.

## [Non rilasciato]

### Aggiunto
- Dashboard Cloud Monitoring `EGM Mini ETL` in Terraform (`dashboard.json.tftpl`): KPI delle ultime 24 ore (run riuscite, fallite, saltate, durata p95, task in coda), run per esito con la tabella "Ultime run", durata media e p95 con la tabella "Run più lente", problemi con la causa, alert aperti, tentativi dello Scheduler per codice HTTP, richieste al servizio, log `WARNING` e superiori; link con `terraform output dashboard_url` (#5).
- Metrica dai log `etl/scheduler_attempts` (tentativi dello Scheduler per codice HTTP) e Log Analytics sul bucket `_Default`, per le tabelle SQL della dashboard (#5).
- Campo `error_type` (nome dell'eccezione) nei log di `run.failed` e dei ritentativi di extract (#5).
- Identità della pipeline (#7): `bootstrap.py --step wif` allinea pool e provider WIF e crea `terraform-plan` (sola lettura, ogni ref) e `terraform-apply` (solo da `main`); l'account di deploy passa a Terraform con permessi solo sul servizio, sul repository delle immagini e sull'account di runtime, più `run.viewer` (sola lettura) sul progetto, e solo da `main`.
- Stato di Terraform su GCS (`<project>-tfstate`, cartella per ambiente, versioning): `backend "gcs"` con `envs/test.gcs.tfbackend`, bucket creato da `tools/bootstrap/bootstrap.py --step state`, idempotente. Stato di TEST migrato (#6).
- Alert via email in Terraform (`monitoring.tf`): metriche `etl/run_count` ed `etl/run_duration` dai log e sette alert (run fallita, run saltate, run lenta, nessuna run riuscita, coda che cresce, errori 5xx, Scheduler), ciascuno con il link al runbook (#4).
- Runbook completo nel README, con le email di apertura e di chiusura degli alert (#4).
- Contesto di log per run: ogni riga emessa durante una run riporta `run_key`, `correlation_id`, `flow` e `task_type`; campo `logging.googleapis.com/trace` da `X-Cloud-Trace-Context` (#20).
- API Error Reporting attivata via Terraform: gli errori dell'app compaiono raggruppati con lo stack trace (#20, PR #32).
- Run serializzate su GCP (ADR 0001):
  - `POST /runs` calcola `run_key = flusso@slot`, registra la run e crea il task;
  - `POST /tasks/{tipo}` applica `MAX_WAIT`, prende il lucchetto ed esegue extract → transform → load;
  - registro delle run su Firestore (`runs/{run_key}`) e coda Cloud Tasks `etl-main` con un task alla volta;
  - `force` per rilanciare una run già chiusa.

  (#2, PR #26)
- Eventi del ciclo di vita nei log: `run.queued`, `run.started`, `run.completed`, `run.failed`, `run.skipped` e `run.duplicate`, con i campi `run_key` e `correlation_id` (#2, PR #26).
- `README.md` completo: architettura, avvio in locale, configurazione, ambienti, rilascio, osservabilità, runbook, contribuire, decisioni (#23, PR #25).
- ADR 0001–0004: run, ambienti, rilascio CI/CD, osservabilità (#1, #17, #18, #19).
- Campo `severity` nei log JSON per Cloud Logging (#3).
- Protezione di `main`: si entra solo con PR e con i controlli `test` e `docker-build` verdi (#12).
- Licenze dei componenti di terzi in `.claude/THIRD_PARTY_NOTICES.md`.

### Modificato
- I duplicati sono l'evento `run.duplicate` con `reason` (`already_registered`, `running`, `closed`, `unknown_run`) e non più `run.skipped`, che resta solo per `max_wait` (ADR 0004, modifica del 2026-12-10, #20).
- Lo slot di una run è arrotondato al minuto e un lancio manuale dello Scheduler usa l'ora attuale invece dello slot successivo; nuovo evento `run.manual` (#28).
- Terraform ignora le etichette della revisione di Cloud Run, che mette il deploy: l'`apply` non crea più revisioni inutili. `tfplan` in `.gitignore` (PR #32).
- Tutte le risorse GCP spostate da `europe-west8` (Milano) a `europe-west1` (Belgio), perché Cloud Tasks non è disponibile a Milano (PR #27).
- Lo Scheduler chiama `POST /runs` invece di `POST /jobs`. `/jobs` e i worker restano per `docker compose` (#2).
- Timeout di Cloud Run portato a 20 minuti (#2).
- Il repository è ora pubblico, `Bynca/bynca-etl`, importato senza la storia precedente (#12).

### Problemi noti
- Una run fallita manda due email: "Run fallita" ed "Errori del servizio", perché `/tasks` risponde 500 per far ritentare Cloud Tasks (#4).
- `terraform apply` si lancia ancora a mano dal Mac della persona (#21).
- Lo store dei dati di business su GCP è SQLite in `/tmp`: si perde a ogni nuova istanza (#22).
