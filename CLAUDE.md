# CLAUDE.md

## Panoramica
Pipeline ETL asincrona in Python 3.12 con FastAPI su Cloud Run (`europe-west8`), store SQLite e code in-memory o Redis.

## Comandi di sviluppo
- Lint e formattazione: `uv run ruff check . && uv run ruff format --check .`
- Test: `uv run pytest -v`
- Bootstrapper dry-run: `uv run python tools/bootstrap/bootstrap.py --dry-run`

## Flusso ETL
1. `extract`: gestisce retry su errori transitori (`TransientExtractError`).
2. `transform`: normalizza, deduplica e applica le regole di business.
3. `load`: scrittura idempotente sullo store.
