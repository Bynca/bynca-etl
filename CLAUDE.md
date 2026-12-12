# CLAUDE.md

## Panoramica
Pipeline ETL asincrona in Python 3.13 con FastAPI su Cloud Run (`europe-west1`), run serializzate con Cloud Tasks e registro su Firestore (ADR 0001); persistenza secondo l'ADR 0005 (Firestore per lo stato, Cloud Storage per i file, cronistoria nel bucket di log `cronistoria-run`); dati di prova su un Postgres di laboratorio. Alert via email ed Error Reporting (ADR 0004).

## Comandi di sviluppo
- Lint e formattazione: `uv run ruff check . && uv run ruff format --check .`
- Test: `uv run pytest -v`
- Bootstrap dry-run: `uv run python tools/bootstrap/bootstrap.py --dry-run` (oggi crea il bucket dello stato Terraform)
- Terraform init: `terraform -chdir=infra/terraform init -backend-config=envs/test.gcs.tfbackend` (stato su GCS)

## Flusso ETL
1. `extract`: gestisce retry su errori transitori (`TransientExtractError`).
2. `transform`: normalizza, deduplica e applica le regole di business.
3. `load`: scrittura idempotente; la pubblicazione verso la webapp è rimandata (#68, #69).

## Log
- JSON con `severity`; durante una run `run_key` e `correlation_id` arrivano dal contesto (`etl.logging.log_context`): non passarli a mano.
- Alert e metriche dai log dipendono dai nomi degli eventi: se cambi un evento `run.*`, aggiorna `infra/terraform/monitoring.tf`, le query in `infra/terraform/sql/` e il runbook.
- Eventi `run.*` come da ADR 0004: `run.skipped` solo per run davvero `skipped` in Firestore, i duplicati sono `run.duplicate` con `reason`.

## Orari
- Si salva in UTC; giorno e ora italiani solo con `etl.orario.ora_italiana`. Mai `.date()` su un orario UTC.

## Secret
- Secret dell'app in Secret Manager (`infra/terraform/secrets.tf`, solo la cassaforte vuota); il valore lo carica la persona. Mai in codice, log, stato Terraform o chat. Dove va cosa: `docs/sviluppo.md`.

## Regole di lavoro
- Repository: `Bynca/bynca-etl`. `main` è protetto: si arriva solo tramite PR con CI verde.
- Ogni lavoro parte da una issue (template `.github/ISSUE_TEMPLATE/factory.yml`); le decisioni stanno negli ADR in `docs/adr/`.
- Se una modifica cambia un flusso (avvio, configurazione, ambienti, rilascio, osservabilità, runbook), aggiorna la pagina corrispondente in `docs/` nella stessa PR. Il `README.md` resta breve: solo cos'è, avvio rapido e link.
- `CHANGELOG.md`: una riga per PR, scritta per chi usa o gestisce il servizio; i dettagli stanno nella PR.
