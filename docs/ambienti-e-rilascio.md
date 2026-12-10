# Ambienti e rilascio

[← README](../README.md)

## Ambienti

Un progetto GCP per ambiente, stesso codice Terraform ([ADR 0002](adr/0002-ambienti-infrastruttura-come-codice.md)).

| Ambiente | Progetto | Stato |
|---|---|---|
| `test` | progetto attuale (vedi `infra/terraform/terraform.tfvars`) | Attivo. Budget `egm-mini-etl-test`, 10 €/mese, solo avvisi |
| `prod` | da creare (#9) | Si crea insieme al bootstrap (#8) |

**I tre livelli:**

| Livello | Cosa | Chi |
|---|---|---|
| 0 · Progetto | Progetto, fatturazione, budget | La persona |
| 1 · Bootstrap | Bucket dello stato (`--step state`, #6); pool e provider WIF, account `terraform-plan` e `terraform-apply` (`--step wif`, #7); API di base (#8) | La persona, con `tools/bootstrap/bootstrap.py` |
| 2 · Ambiente | Tutto il resto | La pipeline, con `terraform apply` (#21) |

## Stato di Terraform

Sta nel bucket `<PROJECT_ID>-tfstate`, nella cartella dell'ambiente (`test/`), con le versioni attive: se un salvataggio si rovina, si torna a quello prima. Lo crea il bootstrap, che si può rilanciare senza danni:

```bash
uv run python tools/bootstrap/bootstrap.py --step state --dry-run   # mostra cosa farebbe
uv run python tools/bootstrap/bootstrap.py --step state             # "Nessuna modifica" se c'è già
```

Il file `infra/terraform/envs/<env>.gcs.tfbackend` dice a Terraform quale bucket e quale cartella usare. Così lo stato è lo stesso da qualsiasi macchina e, con #21, dalla pipeline.

## Applicare una modifica

**Oggi** `terraform apply` si lancia a mano. Il `.env` deve contenere `TF_VAR_alert_email`: senza, `terraform plan` chiede l'indirizzo.

```bash
set -a && source .env && set +a
cd infra/terraform && terraform init -backend-config=envs/test.gcs.tfbackend
terraform plan -out=tfplan && terraform apply tfplan && rm tfplan
```

Dopo l'`apply`, `terraform plan` deve rispondere "No changes". Le modifiche a `infra/terraform/` passano comunque da una PR.

Due persone (o la persona e la pipeline) non possono fare `apply` insieme: il backend GCS blocca lo stato durante l'operazione.

## Identità della pipeline

GitHub Actions entra in GCP con WIF, senza chiavi. Il provider accetta solo questo repository; ogni account limita anche il ref:

| Account | Gestito da | Permessi | Da quale ref |
|---|---|---|---|
| `terraform-plan` | bootstrap | sola lettura (`viewer`, `iam.securityReviewer`); legge lo stato senza lucchetto (`plan -lock=false`) | qualsiasi (piani sulle PR, #21) |
| `terraform-apply` | bootstrap | i servizi gestiti da Terraform, più `projectIamAdmin` per i ruoli di runtime; scrive lo stato | `refs/heads/main` |
| `egm-mini-etl-deploy` | Terraform | `run.developer` e `run.invoker` (per la prova finale) sul solo servizio, `artifactregistry.writer` sul solo repository, `serviceAccountUser` sul solo account di runtime; sul progetto solo `run.viewer` (sola lettura), perché `gcloud run deploy` legge lo stato dell'operazione | `refs/heads/main` |

Pool, provider e i due account di Terraform stanno nel bootstrap e non in Terraform: sono le credenziali con cui la pipeline lancia Terraform, e un errore di Terraform non deve poterle togliere. I ruoli sono le costanti `PLAN` e `APPLY` in `tools/bootstrap/bootstrap.py`: se Terraform gestisce un servizio nuovo, si aggiunge lì il suo ruolo e si rilancia `--step wif`.

> Da completare:
> - procedura "nuovo ambiente" passo per passo (#8).

## Rilascio

GitHub Flow ([ADR 0003](adr/0003-rilascio-ci-cd.md)):

```
feat/<issue>-<slug> ──PR──► main ──(automatico)──► TEST
                              └── tag vX.Y.Z ──(avvio manuale, poi approvazione)──► PROD
```

- Ogni modifica parte da una issue e arriva su `main` **solo tramite PR**. `main` è protetto: servono i controlli `test` e `docker-build` verdi e non sono ammessi push diretti, nemmeno dagli admin.
- **CI** (`.github/workflows/ci.yml`), a ogni PR e push su `main`: lint, test, build Docker.
- **Deploy su TEST** (`.github/workflows/deploy.yml`): parte da solo dopo ogni merge, se la CI su `main` è verde. Uno alla volta:
  1. costruisce l'immagine del commit e la pubblica;
  2. aggiorna Cloud Run con quell'immagine, indicata per impronta (digest) e non per nome;
  3. **prova finale** (`tools/smoke_test.py`): chiama `/health` e lancia una run vera. Se non finisce `completed`, il deploy è rosso.

  **Se il deploy è rosso alla prova finale**, la versione nuova è già in linea: guarda il [runbook](runbook.md#errori-del-servizio) per tornare a quella prima.

  Si può lanciare anche a mano: Actions → Deploy → Run workflow, oppure `gh workflow run Deploy --ref main`.

> Da completare:
> - piano Terraform sulle PR e controllo settimanale delle derive (#21);
> - rilascio PROD dal tag con promozione per digest e rollback (#11).
