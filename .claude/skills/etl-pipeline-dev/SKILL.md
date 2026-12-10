---
name: etl-pipeline-dev
description: Sviluppa, testa e debugga la pipeline ETL (run, extract, transform, load), retry, idempotenza, registro delle run e worker in src/etl/.
---

Usa questa skill per codice in `src/etl/`, test in `tests/` e ciclo di vita delle run (`queued` -> `running` -> `completed` / `failed` / `skipped`).

- Su GCP: `src/etl/api.py` (`POST /runs`, `POST /tasks/{tipo}`), `src/etl/runs/` (`service.py` lancio ed esecuzione, `ledger.py` transizioni del registro, `facade.py` logica per `tipo`), adapter in `src/etl/adapters/` (Firestore, Cloud Tasks, versioni in memoria).
- In locale con `docker compose`: `POST /jobs` e i worker `src/etl/workers/run_extract.py`, `run_transform.py`, `run_load.py`, `cli.py`.
- Log: dentro una run `run_key` e `correlation_id` arrivano da `etl.logging.log_context`; eventi `run.*` come da ADR 0004. Se cambi un evento, aggiorna `infra/terraform/monitoring.tf` e il runbook.
- Verifica locale sempre con `uv run ruff check .`, `uv run ruff format --check .` e `uv run pytest -v`.
