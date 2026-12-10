---
name: gcp-etl-ops
description: Gestisce Terraform in infra/terraform, GitHub Actions WIF, Cloud Run, Cloud Scheduler, Cloud Tasks, Firestore, log, alert ed Error Reporting su project-4f993c8c-6133-4d5d-874 (europe-west1).
---

Usa questa skill per infrastruttura GCP, CI/CD, Cloud Run, Cloud Scheduler e Cloud Logging.

- Carica `.env` (`set -a && source .env && set +a`).
- Terraform: `terraform -chdir=infra/terraform init -backend-config=envs/test.gcs.tfbackend` (stato su GCS), poi `fmt`, `validate`, `plan` / `apply`. Il bucket dello stato lo crea `tools/bootstrap/bootstrap.py --step state`.
- Terraform in CI (#21): piano come commento sulla PR e controllo derive ogni lunedì (`terraform.yml`), `apply` in `deploy.yml` prima del deploy; si ferma se il piano cancella risorse. Email degli alert: secret `ALERT_EMAIL`.
- Secret dell'app: `infra/terraform/secrets.tf` (senza valore), procedura in `docs/sviluppo.md`. Non leggere né stampare mai i valori.
- CI/CD: `gh run list --repo "Bynca/bynca-etl" --limit 5`.
- Deploy: `.github/workflows/deploy.yml` (automatico dopo CI verde su `main`, o a mano; auth WIF; prova finale `tools/smoke_test.py`). Variabili repo (già impostate): `GCP_PROJECT_ID`, `GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_DEPLOY_SERVICE_ACCOUNT`. Pool, provider e account `terraform-plan`/`terraform-apply`: `tools/bootstrap/bootstrap.py --step wif`. Account di deploy e suoi permessi (sul servizio, sul repository e sull'account di runtime; sul progetto solo `run.viewer`; solo da `main`): `infra/terraform/main.tf`.
- Il servizio Cloud Run è privato (invocabile solo dallo Scheduler via OIDC).
- Runtime e log: `curl -sS -H "Authorization: Bearer $(gcloud auth print-identity-token)" "<CLOUD_RUN_URL>/health"` (serve `roles/run.invoker` sul tuo utente), `gcloud scheduler jobs describe egm-mini-etl-schedule --project="$PROJECT_ID" --location="europe-west1"`, `gcloud logging read`.
- Alert: `infra/terraform/monitoring.tf` (canale email, metriche `etl/run_count` ed `etl/run_duration`, 7 alert policy). L'email arriva da `TF_VAR_alert_email` nel `.env`: mai nei file versionati. Cosa fare per ogni alert: `docs/runbook.md`.
- Dashboard `EGM Mini ETL`: `infra/terraform/dashboard.json.tftpl` (JSON della console); link con `terraform -chdir=infra/terraform output dashboard_url`. Dopo una modifica il `plan` deve dire "No changes" (JSON scritto come lo restituisce l'API).
