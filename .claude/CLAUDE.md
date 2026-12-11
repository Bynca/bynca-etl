# EGM Mini ETL — Project Harness

- Repo: `Bynca/bynca-etl` (FastAPI + pipeline ETL `extract` -> `transform` -> `load`). `main` protetto: solo PR con CI verde, merge solo dopo il via della persona.
- GCP project: `project-4f993c8c-6133-4d5d-874`, region: `europe-west1`.
- Risorse GCP: Cloud Run `egm-mini-etl-api`, Artifact Registry `europe-west1-docker.pkg.dev/project-4f993c8c-6133-4d5d-874/egm-mini-etl`, Cloud Scheduler e Cloud Tasks: un job e una coda `etl-<flusso>` per flusso, dalla tabella in `infra/terraform/flussi.tf` (`docs/flussi.md`); caricamenti sulla coda `etl-load`; registro Firestore `runs/{run_key}`, deploy CI/CD via GitHub Actions + WIF su `main`. Identità: `terraform-plan` (lettura, ogni ref), `terraform-apply` e `egm-mini-etl-deploy` (solo `refs/heads/main`), vedi `docs/ambienti-e-rilascio.md`.
- Prima dei comandi GCP/Terraform: `set -a && source .env && set +a`.
- Prima di commit/push: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -v`.
- Non committare mai `infra/terraform/.terraform/` o `*.tfstate*`.
- Log: contesto di run automatico, trace da `X-Cloud-Trace-Context`, eventi `run.*` (ADR 0004). Query per run: `jsonPayload.run_key="<run_key>"`.
- Alert email in `infra/terraform/monitoring.tf` (ADR 0004); indirizzo solo in `TF_VAR_alert_email` (`.env`), runbook in `docs/runbook.md`. Error Reporting attivo. Dashboard `EGM Mini ETL` (`dashboard.json.tftpl`, link: `terraform output dashboard_url`) e `EGM Mini ETL – Costi` (`dashboard_costi.json.tftpl`, `costi.tf`, link: `terraform output dashboard_costi_url`).
- Terraform: stato su GCS (`gs://<project>-tfstate/test`, `terraform init -backend-config=envs/test.gcs.tfbackend`), `apply` automatico nel workflow Deploy dopo il merge su `main` (quindi il via al merge vale anche per l'`apply`), a mano dalla persona solo se il piano cancella risorse; il deploy su TEST è il workflow Deploy, automatico dopo la CI verde su `main` (avvio manuale sempre possibile).
