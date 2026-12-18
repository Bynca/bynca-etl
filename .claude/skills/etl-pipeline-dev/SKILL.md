---
name: etl-pipeline-dev
description: Sviluppa, testa e debugga la pipeline ETL di Bynca/bynca-etl in src/etl/ (run, extract, transform, load, recupero), con idempotenza, ritentativi e registro delle run.
---

Usa questa skill per codice in `src/etl/` e test in `tests/`. Le regole d'oro della business logic stanno nel vademecum tecnico (`backend/specifiche/etl-job-idempotenza-cache.md`); le decisioni negli ADR 0001 (job) e 0005 (idempotenza e dati).

## Dove sta cosa

| Parte | File |
|---|---|
| API | `src/etl/api.py`: `POST /runs` (lancio, con `force`), `POST /tasks/{tipo}` (chiamato da Cloud Tasks) |
| Run | `src/etl/runs/`: `service.py` lancio, esecuzione e `recupero`; `ledger.py` transizioni; `facade.py` lavoro per `tipo` (`<flusso>` poi `<flusso>-load`); `models.py` `run_key = flusso@slot` |
| Collettore | `bynca-collettore` (libreria privata, tag in `pyproject.toml`, ADR 0007 e 0009): `COMANDI_COLLETTORE` in `facade.py` dice quale flusso usa quale comando (oggi `main` → `prova`); `main-load` controlla il manifest |
| Dominio | `src/etl/domain/`: `extract.py`, `transform.py`, `simulation.py` (dati simulati per i flussi senza un comando del collettore) |
| Porte e adapter | `src/etl/ports.py`; `src/etl/adapters/` (Firestore, Cloud Tasks, Postgres e versioni in memoria) |
| Orari | `src/etl/orario.py`: si salva in UTC, giorno e ora italiani solo con `ora_italiana` |

## Regole

- Stati: `queued` → `running` → `completed` / `failed` / `skipped`. Stessa `run_key`, stesso risultato: l'ora viene dallo slot, mai dall'orologio.
- Errore temporaneo → eccezione (`TransientExtractError`), Cloud Tasks ritenta; errore nei dati → `failed` con `error_type`.
- Ogni servizio esterno dietro una porta con adapter in memoria; in locale registro e coda sono in memoria e il task gira nello stesso processo.
- Log: dentro una run `run_key` e `correlation_id` arrivano da `etl.logging.log_context`. Eventi `run.*` come da ADR 0004: se ne cambi uno, aggiorna `infra/terraform/monitoring.tf`, `infra/terraform/sql/` e il runbook.
- Verifica sempre: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -v`.
