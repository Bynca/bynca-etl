# ADR 0002 · Ambienti e infrastruttura come codice

- **Stato:** accettato il 2026-12-07, approvazione su [#17](https://github.com/Bynca/bynca-etl/issues/17)
- **Data:** 2026-12-07
- **Issue:** #17 (decisione); #6, #7, #8, #9, #21 (implementazione)

## Contesto

Oggi esiste un solo ambiente, TEST (`project-4f993c8c-6133-4d5d-874`), e non è riproducibile:

| Problema | Effetto |
|---|---|
| Stato Terraform solo sul Mac della persona (`infra/terraform/terraform.tfstate`) | Da un'altra macchina o dalla CI, Terraform crede che non esista niente. È già successo il 2026-12-06: le risorse sono state adottate con blocchi `import` |
| WIF e account di deploy creati a mano con gcloud | Non si possono ricreare su un altro progetto; l'account di deploy ha ruoli su tutto il progetto |
| `terraform.tfvars` con progetto e immagine di TEST | Non c'è modo di descrivere un secondo ambiente |
| Primo `apply` su un progetto vuoto | Fallisce: Cloud Run vuole un'immagine, ma il repository Artifact Registry nasce nello stesso apply |
| `terraform apply` lanciato a mano | Nessuna traccia di chi ha cambiato cosa; rischio di applicare da un branch non rilasciato |

La persona vuole che ogni ambiente sia **automatizzato, ripetibile e portabile**:
- PROD sarà un nuovo progetto (#9);
- TEST resta il progetto attuale;
- in futuro potrebbero servire altri ambienti.

## Decisione

### 1. Un progetto GCP per ambiente, stesso codice

- Ogni ambiente (`test`, `prod`, eventuali altri) è un **progetto GCP separato**. L'isolamento lo dà il progetto: permessi, quote, costi e dati non si mescolano.
- Il codice Terraform in `infra/terraform/` è **unico**. Cosa cambia tra gli ambienti sta in `infra/terraform/envs/<env>.tfvars`: progetto, regione, frequenza dello Scheduler, soglie degli alert.
- I nomi delle risorse sono uguali in tutti gli ambienti (`egm-mini-etl-api`, `etl-main`…), perché ogni ambiente vive nel suo progetto.
- Nei file `.tf` non compare nessun id di progetto.
- **Valori non segreti ma personali**, come l'email degli alert: non stanno nei `tfvars` versionati. Arrivano dalla pipeline come `TF_VAR_*`, letti da un **secret** di GitHub (modifica del 2026-12-10, #21: il repository è pubblico e le variabili si leggono nei log).
- **Secret:** vanno in Secret Manager (#13).

### 2. Tre livelli, ciascuno con il suo esecutore

| Livello | Cosa crea | Chi lo esegue | Quando |
|---|---|---|---|
| **0 · Progetto** | Progetto, collegamento alla fatturazione, budget con avvisi, accessi delle persone | La persona, dalla console o con gcloud (#9) | Una volta per ambiente |
| **1 · Bootstrap** | API di base; bucket dello stato; pool e provider WIF per GitHub; account `terraform-plan` e `terraform-apply` | La persona, con `tools/bootstrap/bootstrap.py --env <env>` | Una volta per ambiente; si può rilanciare quando si vuole |
| **2 · Ambiente** | Tutto il resto: API applicative, Artifact Registry, Cloud Run, Scheduler, Cloud Tasks, Firestore, account di runtime, Scheduler, task e deploy, monitoring, secret | La pipeline, con `terraform apply` (ADR 0003, #21) | A ogni rilascio |

**Perché il livello 1 non sta in Terraform.** WIF e account di Terraform sono le credenziali con cui la pipeline esegue Terraform. Se li gestisse Terraform stesso, un errore potrebbe togliere alla pipeline l'accesso necessario per correggerlo, e lo stato che li descrive dovrebbe esistere prima del bucket che lo ospita. Uno script piccolo e idempotente è più semplice e si può rieseguire senza rischi.

**Il bootstrap è idempotente.** Per ogni risorsa lo script controlla se esiste:
- se non c'è, la crea;
- se c'è, ne allinea la configurazione (versioning del bucket, condizione del provider, ruoli);
- se è già allineata, non tocca niente.

Ha un'opzione `--dry-run` che elenca le azioni senza eseguirle. Alla fine stampa le variabili da copiare nel GitHub Environment.

### 3. Stato Terraform su GCS, nel progetto dell'ambiente

- Un bucket per ambiente, **nel progetto dell'ambiente stesso** (per esempio `<project_id>-tfstate`), con versioning attivo, accesso uniforme a livello di bucket e senza accesso pubblico.
- Backend `gcs`, configurato all'`init` con `-backend-config="bucket=…"` e prefisso `egm-mini-etl`.
- Tenere lo stato nel progetto dell'ambiente vuol dire che le credenziali di TEST non possono leggere né scrivere lo stato di PROD.
- Il backend `gcs` gestisce il lock dello stato. I piani delle PR girano con `-lock=false` e un account in sola lettura (ADR 0003).

### 4. Identità della CI per ambiente

| Account | Livello | Permessi | Condizione WIF |
|---|---|---|---|
| `terraform-plan` | 1 | Lettura sul progetto, lettura del bucket dello stato | Solo il repository `Bynca/bynca-etl` |
| `terraform-apply` | 1 | Ruoli necessari a creare le risorse del livello 2, sul solo progetto dell'ambiente | test: `refs/heads/main`; prod: `refs/tags/v*` |
| `egm-mini-etl-deploy` | 2 | `roles/run.developer` sul servizio, `roles/artifactregistry.writer` sul repository, `roles/iam.serviceAccountUser` sull'account di runtime | Come `terraform-apply` |

Il pool e il provider esistenti su TEST vengono **allineati, non ricreati**: un pool cancellato resta riservato per 30 giorni. I ruoli esatti di `terraform-apply` si definiscono in #7, partendo dalle risorse effettivamente gestite e senza ruoli a livello di organizzazione.

### 5. Primo apply su un progetto vuoto

Al primo apply, la variabile dell'immagine usa il segnaposto pubblico `us-docker.pkg.dev/cloudrun/container/hello`. Poi il deploy (ADR 0003) imposta l'immagine vera, e Terraform la ignora già (`lifecycle.ignore_changes`).

### 6. Procedura "nuovo ambiente"

Da scrivere passo per passo nel `README.md` (sezione "Ambienti", #23):

1. **Persona:** crea il progetto, lo collega alla fatturazione e imposta un budget con avvisi (livello 0).
2. **Persona:** aggiunge `infra/terraform/envs/<env>.tfvars` con una PR.
3. **Persona:** lancia `uv run python tools/bootstrap/bootstrap.py --env <env>`, prima con `--dry-run` (livello 1).
4. **Persona:** crea il GitHub Environment `<env>` e incolla le variabili stampate dal bootstrap.
5. **Pipeline:** il primo rilascio esegue `terraform apply` e il deploy (livello 2).

### 7. Come si verifica che sia ripetibile

| Controllo | Atteso |
|---|---|
| Rilanciare il bootstrap | "Nessuna modifica" |
| Rilanciare `terraform apply` senza cambiamenti | "No changes" |
| Clone pulito, `terraform init` + `plan` | "No changes": lo stato non dipende da una macchina |
| Controllo settimanale delle derive (#21) | `terraform plan -detailed-exitcode` su ogni ambiente; fallisce se qualcuno ha cambiato qualcosa a mano |
| Nuovo progetto vuoto | La procedura della sezione 6 porta all'ambiente funzionante senza passi non scritti |

## Conseguenze

| Issue | Cosa realizza |
|---|---|
| #6 | Bucket dello stato (dal bootstrap) e migrazione dello stato di TEST |
| #7 | Le tre identità; account di deploy in Terraform con permessi minimi; WIF allineato dal bootstrap |
| #8 | `envs/*.tfvars`, `bootstrap.py` funzionante, immagine segnaposto, procedura nel README |
| #9 | Progetto PROD (livello 0, solo la persona) |
| #21 | La pipeline diventa l'unica ad applicare il livello 2 |
| #23 | Sezione "Ambienti" del README |

- **Cosa cambia per la persona:** dopo #21 non lancia più `terraform apply` dal Mac. In locale resta possibile `terraform plan` con le proprie credenziali, per controllo.
- **Rischio:** `terraform-apply` ha permessi ampi sul progetto. Mitigazioni: è usabile solo da `main` (test) o dai tag `v*` (prod), non ha chiavi (solo WIF) e ogni uso è tracciato nella pipeline e negli audit log.
- **Teardown di un ambiente:** si fa con `terraform destroy` dalla pipeline o in locale, poi si cancella il progetto. Il bucket dello stato e il database Firestore vanno cancellati a mano, di proposito.

## Fonti

Riferimenti alla documentazione ufficiale: non sono stati riletti nella stesura di questo ADR e vanno verificati in implementazione.

- Terraform, backend `gcs`: https://developer.hashicorp.com/terraform/language/backend/gcs
- Workload Identity Federation con GitHub Actions: https://cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines
- Pool WIF cancellati riservati per 30 giorni: https://cloud.google.com/iam/docs/manage-workload-identity-pools-providers
- Immagine di esempio Cloud Run: https://cloud.google.com/run/docs/quickstarts/deploy-container

Non verificati: l'elenco minimo dei ruoli di `terraform-apply`, da definire in #7.
