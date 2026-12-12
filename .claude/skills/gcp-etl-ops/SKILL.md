---
name: gcp-etl-ops
description: Gestisce Terraform in infra/terraform, GitHub Actions con WIF, Cloud Run, Cloud Scheduler, Cloud Tasks, Firestore, Cloud Storage, log, cronistoria, alert ed Error Reporting di Bynca/bynca-etl sul progetto project-4f993c8c-6133-4d5d-874 (europe-west1).
---

Usa questa skill per infrastruttura GCP, CI/CD, deploy, log e alert di `Bynca/bynca-etl`.

## Prima di tutto

- Carica `.env`: `set -a && source .env && set +a`.
- Mai committare `infra/terraform/.terraform/` o `*.tfstate*`; cancella i file di piano dopo l'uso.
- Mai leggere o stampare i valori dei secret. Il valore lo carica la persona (`docs/sviluppo.md`).
- Apply a mano, IAM, bootstrap e spese li fa la persona. Il merge su `main` vale anche per l'`apply`.

## Dove sta cosa

| Cosa | File o comando |
|---|---|
| Stato Terraform | GCS: `terraform -chdir=infra/terraform init -backend-config=envs/test.gcs.tfbackend`; bucket creato da `tools/bootstrap/bootstrap.py --step state` |
| Flussi e orari | `infra/terraform/flussi.tf` (un job Scheduler e una coda `etl-<flusso>` per flusso; coda `etl-load` per i caricamenti), `docs/flussi.md` |
| Servizio, account, deploy | `infra/terraform/main.tf`; WIF, `terraform-plan` e `terraform-apply`: `tools/bootstrap/bootstrap.py --step wif` |
| Archivio file | `infra/terraform/storage.tf`: bucket `<progetto>-files`, versioni, `cache/pagine_del_giorno/` per 8 giorni |
| Secret | `infra/terraform/secrets.tf` (solo la cassaforte vuota) |
| Modelli | `infra/terraform/modelli.tf` (chiave di Gemini Decision, mai legata agli account di runtime o Terraform) |
| Alert | `infra/terraform/monitoring.tf`: canale email, metriche `etl/run_count` ed `etl/run_duration`, 7 alert policy; email solo da `TF_VAR_alert_email`; cosa fare: `docs/runbook.md` |
| Cronistoria | `infra/terraform/cronistoria.tf`: bucket di log `cronistoria-run`, 10 anni, query da Log Analytics (`infra/terraform/sql/`) |
| Dashboard | `dashboard.json.tftpl` (`terraform output dashboard_url`) e `dashboard_costi.json.tftpl` con `costi.tf` (`terraform output dashboard_costi_url`). Dopo una modifica il `plan` dice "No changes" |

## CI/CD

| Workflow | Cosa fa |
|---|---|
| `ci.yml` | ruff e pytest su ogni PR |
| `terraform.yml` | piano come commento sulla PR; controllo derive ogni lunedì |
| `deploy.yml` | dopo la CI verde su `main` (o a mano): `apply`, deploy su Cloud Run, prova finale `tools/smoke_test.py` (run del flusso `main`). Si ferma se il piano cancella risorse |

Stato: `gh run list -R Bynca/bynca-etl --limit 5`.

## Controlli a runtime

- Il servizio Cloud Run è privato. Salute: `curl -sS -H "Authorization: Bearer $(gcloud auth print-identity-token)" "$(terraform -chdir=infra/terraform output -raw cloud_run_url)/health"` (serve `roles/run.invoker` sul tuo utente).
- Job e code: `gcloud scheduler jobs describe etl-<flusso> --location=europe-west1 --project="$PROJECT_ID"`, `gcloud tasks queues list --location=europe-west1 --project="$PROJECT_ID"`.
- Log: `gcloud logging read` con `jsonPayload.run_key` o `jsonPayload.event="run.*"`; storico lungo dalla cronistoria.
