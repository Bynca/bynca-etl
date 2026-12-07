---
name: etl-pipeline-dev
description: Sviluppa, testa e debugga la pipeline ETL (ingest, extract, transform, load), retry/DLQ, idempotenza e worker in src/etl/.
---

Usa questa skill per codice in `src/etl/`, test in `tests/` e avanzamento job (`queued` -> `completed` / `failed`).

- Controlla `src/etl/api.py`, `src/etl/workers/run_extract.py`, `run_transform.py`, `run_load.py`, `cli.py`.
- Verifica locale sempre con `uv run ruff check .`, `uv run ruff format --check .` e `uv run pytest -v`.
