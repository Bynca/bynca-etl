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
| 1 · Bootstrap | API di base (`--step apis`, #21); bucket dello stato (`--step state`, #6); pool e provider WIF, account `terraform-plan` e `terraform-apply` (`--step wif`, #7) | La persona, con `tools/bootstrap/bootstrap.py` |
| 2 · Ambiente | Tutto il resto | La pipeline, con `terraform apply` |

## Stato di Terraform

Sta nel bucket `<PROJECT_ID>-tfstate`, nella cartella dell'ambiente (`test/`), con le versioni attive: se un salvataggio si rovina, si torna a quello prima. Lo crea il bootstrap, che si può rilanciare senza danni:

```bash
uv run python tools/bootstrap/bootstrap.py --step state --dry-run   # mostra cosa farebbe
uv run python tools/bootstrap/bootstrap.py --step state             # "Nessuna modifica" se c'è già
```

Il file `infra/terraform/envs/<env>.gcs.tfbackend` dice a Terraform quale bucket e quale cartella usare. Così lo stato è lo stesso da qualsiasi macchina e dalla pipeline.

## Applicare una modifica

Si cambia `infra/terraform/` in una PR, e il resto lo fa la pipeline:

1. **Sulla PR** arriva un commento con il piano: cosa cambierebbe su TEST.
2. **Dopo il merge** il workflow Deploy applica il piano, prima di pubblicare l'applicazione. **Il merge vale come via libera.**
3. **Ogni lunedì** il workflow Terraform cerca differenze fra il codice e TEST. Se è rosso, qualcuno ha cambiato qualcosa a mano: o si riporta la modifica nel codice, o si rilancia il Deploy, che rimette le cose come nel codice.

### Se il Deploy si ferma con "Il piano cancella risorse"

È una protezione: la pipeline non cancella niente da sola. Leggi nel messaggio cosa sparirebbe. Se è quello che vuoi, applica a mano e poi rilancia il Deploy (`gh workflow run Deploy --ref main`). Se non lo è, correggi con una PR.

### A mano

Serve solo in quel caso. Il `.env` deve contenere `TF_VAR_alert_email`; nella pipeline è il secret `ALERT_EMAIL`.

```bash
set -a && source .env && set +a
cd infra/terraform && terraform init -backend-config=envs/test.gcs.tfbackend
terraform plan -out=tfplan && terraform apply tfplan && rm tfplan
```

Dopo l'`apply`, `terraform plan` deve rispondere "No changes".

Due persone (o la persona e la pipeline) non possono fare `apply` insieme: il backend GCS blocca lo stato durante l'operazione.

## Identità della pipeline

GitHub Actions entra in GCP con WIF, senza chiavi. Il provider accetta solo questo repository; ogni account limita anche il ref:

| Account | Gestito da | Permessi | Da quale ref |
|---|---|---|---|
| `terraform-plan` | bootstrap | sola lettura (`viewer`, `iam.securityReviewer`); legge lo stato senza lucchetto (`plan -lock=false`) | qualsiasi (piani sulle PR, controllo settimanale) |
| `terraform-apply` | bootstrap | i servizi gestiti da Terraform, più `projectIamAdmin` per i ruoli di runtime; scrive lo stato | `refs/heads/main` |
| `egm-mini-etl-deploy` | Terraform | `run.developer` e `run.invoker` (per la prova finale) sul solo servizio, `artifactregistry.writer` sul solo repository, `serviceAccountUser` sul solo account di runtime; sul progetto solo `run.viewer` (sola lettura), perché `gcloud run deploy` legge lo stato dell'operazione | `refs/heads/main` |

Pool, provider e i due account di Terraform stanno nel bootstrap e non in Terraform: sono le credenziali con cui la pipeline lancia Terraform, e un errore di Terraform non deve poterle togliere. I ruoli sono le costanti `PLAN` e `APPLY` in `tools/bootstrap/bootstrap.py`: se Terraform gestisce un servizio nuovo, si aggiunge lì il suo ruolo e si rilancia `--step wif`.

> Da completare:
> - procedura "nuovo ambiente" passo per passo (#8).

## Sicurezza

| Cosa | Come è protetta |
|---|---|
| Il servizio | È privato: Google controlla chi chiama (OIDC e `roles/run.invoker`) prima che la richiesta arrivi al programma |
| La rete | Nessuna VPC e nessun firewall da gestire, perché non ci sono macchine né database su GCP ([ADR 0005](adr/0005-idempotenza-load-store-dati.md)). Servirebbe Cloud NAT solo se Supabase chiedesse un indirizzo fisso di provenienza |
| Le identità | Permessi minimi e nessuna chiave da scaricare ([tabella](#identità-della-pipeline)) |
| I secret | In Secret Manager ([come si aggiungono](sviluppo.md#aggiungere-un-secret)). GitHub blocca il push se ne trova uno in un commit |
| I file | Bucket privato, lo usa solo l'account di runtime; tiene le versioni, quindi un file cancellato per errore si recupera |
| Le dipendenze | Dependabot propone gli aggiornamenti ogni lunedì. Le action esterne sono bloccate a un commit preciso |
| Il container | Gira con un utente senza privilegi |
| Il collettore privato | La CI e il Deploy lo installano con una **deploy key in sola lettura** di `bynca-collettore`, la cui parte privata è il secret GitHub `COLLETTORE_DEPLOY_KEY` ([ADR 0009](adr/0009-versioni-collettore.md)). Sta solo in un agente ssh (`.github/actions/chiave-collettore`); nell'immagine entra con `docker build --ssh`, non resta in nessun layer, e la CI lo controlla. Per cambiarla: nuova chiave su `bynca-collettore` (Settings → Deploy keys), `gh secret set COLLETTORE_DEPLOY_KEY` qui e tra i secret di Dependabot, poi si toglie la vecchia |

**Le PR di Dependabot** si trattano come le altre: CI verde e via libera della persona. Su quelle di Terraform il piano non compare, perché Dependabot non riceve i secret: prima del merge va lanciato in locale. Per installare il collettore privato, `COLLETTORE_DEPLOY_KEY` sta anche tra i secret di Dependabot, altrimenti la loro CI fallisce.

## Rilascio

GitHub Flow ([ADR 0003](adr/0003-rilascio-ci-cd.md)):

```
feat/<issue>-<slug> ──PR──► main ──(automatico)──► TEST
                              └── tag vX.Y.Z ──(avvio manuale, poi approvazione)──► PROD
```

- Ogni modifica parte da una issue e arriva su `main` **solo tramite PR**. `main` è protetto: servono i controlli `test` e `docker-build` verdi e non sono ammessi push diretti, nemmeno dagli admin.
- **CI** (`.github/workflows/ci.yml`), a ogni PR e push su `main`: lint, test, build Docker.
- **Deploy su TEST** (`.github/workflows/deploy.yml`): parte da solo dopo ogni merge, se la CI su `main` è verde. Uno alla volta:
  1. applica le modifiche all'infrastruttura, se ce ne sono ([come funziona](#applicare-una-modifica));
  2. costruisce l'immagine del commit e la pubblica;
  3. aggiorna Cloud Run con quell'immagine, indicata per impronta (digest) e non per nome;
  4. **prova finale** (`tools/smoke_test.py`): chiama `/health` e lancia una run vera. Se non finisce `completed`, il deploy è rosso.

  **Se il deploy è rosso alla prova finale**, la versione nuova è già in linea: guarda il [runbook](runbook.md#errori-del-servizio) per tornare a quella prima.

  Si può lanciare anche a mano: Actions → Deploy → Run workflow, oppure `gh workflow run Deploy --ref main`.

> Da completare:
> - rilascio PROD dal tag con promozione per digest e rollback (#11).
