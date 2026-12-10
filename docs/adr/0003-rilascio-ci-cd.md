# ADR 0003 · Rilascio CI/CD

- **Stato:** accettato il 2026-12-07, approvazione su [#18](https://github.com/Bynca/bynca-etl/issues/18)
- **Data:** 2026-12-07
- **Issue:** #18 (decisione); #10, #11, #12, #21 (implementazione)

## Contesto

- `.github/workflows/ci.yml` esegue lint, test e build Docker su PR e su `main`.
- `.github/workflows/deploy.yml` fa build, push e deploy su TEST, ma parte solo a mano e **non è mai stato eseguito**.
- `terraform apply` lo lancia la persona dal Mac.
- Non c'è un ambiente PROD (#9) né un modo per portarci una versione.
- Su un repository privato con piano gratuito la branch protection non è disponibile (errore `403` del 2026-12-06, #12). Per gli Environments con approvatori obbligatori la disponibilità è **da verificare**.

La persona vuole un rilascio **tutto automatizzato, ripetibile e portabile** su altri ambienti. L'ADR 0002 definisce gli ambienti; questo ADR definisce come ci arriva il codice.

## Decisione

### 1. Flusso Git: GitHub Flow

```
feat/12-xyz ──PR──► main ──(automatico)──► TEST
  (CI + piano)        │
                      └── tag vX.Y.Z ──(avvio manuale; approvazione dopo #12)──► PROD
```

- **Branch corti da `main`:** `feat/<issue>-<slug>`, `fix/…`, `docs/…`, `chore/…`. Ogni branch parte da una issue.
- **Commit:** in stile Conventional Commits, con `Refs #<issue>`.
- **PR verso `main`** con CI verde. Nessun push diretto su `main`: è una regola tecnica se #12 lo permette, altrimenti una convenzione scritta in `CLAUDE.md`.
- **Versioni:** SemVer con tag `vX.Y.Z` su un commit di `main`. Ogni tag ha una GitHub Release con note generate.
- **Niente branch `develop` o `release/*`:** con un solo flusso di sviluppo e TEST aggiornato a ogni merge non servono.

### 2. I workflow

| Workflow | Trigger | Cosa fa | Identità GCP |
|---|---|---|---|
| **CI** (`ci.yml`) | PR, push su `main` | Lint, test, build Docker; `terraform fmt -check` e `validate`; sulle PR, `terraform plan` di TEST pubblicato come commento (#21) | `terraform-plan` di TEST (sola lettura, `-lock=false`) |
| **Rilascio TEST** | push su `main` dopo CI verde (#10) | 1) build e push dell'immagine **una sola volta**, tag = sha, digest come output; 2) `terraform apply` su TEST; 3) deploy per digest; 4) smoke test | `terraform-apply` e `egm-mini-etl-deploy` di TEST (condizione `refs/heads/main`) |
| **Rilascio PROD** | tag `vX.Y.Z` (#11) | 1) controlli preliminari; 2) copia dell'immagine da TEST a PROD per digest; 3) `terraform apply` su PROD; 4) deploy per digest; 5) smoke test; 6) GitHub Release | `terraform-apply` e `egm-mini-etl-deploy` di PROD (condizione `refs/tags/v*`) |
| **Derive** | pianificato, una volta a settimana, e manuale (#21) | `terraform plan -detailed-exitcode` su ogni ambiente; fallisce se trova differenze | `terraform-plan` di ogni ambiente |

**Regole comuni:**
- **Un solo rilascio alla volta per ambiente:** `concurrency: release-<env>`, senza cancellare quello in corso.
- **La pipeline non cancella:** se il piano di TEST distrugge o sostituisce risorse, il rilascio si ferma e l'`apply` lo lancia la persona (aggiunta del 2026-12-10, #21).
- **Prima l'infrastruttura, poi l'applicazione.** Terraform non tocca l'immagine (`ignore_changes`), il deploy tocca solo l'immagine.
- **Nessuna chiave JSON di service account:** solo WIF, con le variabili del GitHub Environment.
- **Le action di terze parti** si fissano a una versione. Dependabot le aggiorna, insieme alle dipendenze Python.

### 3. Build una volta, promozione per digest

- L'immagine si costruisce **solo** nel rilascio TEST, dal commit di `main`.
- PROD riceve **esattamente gli stessi byte**: il workflow PROD copia l'immagine dall'Artifact Registry di TEST a quello di PROD, indicandola per digest (`…/api@sha256:…`). Lo strumento si sceglie in #11, per esempio `crane copy` o un comando gcloud equivalente.
- Il deploy usa il digest e non il tag, così un tag spostato non cambia cosa gira.

**Perché copiare invece di far leggere a PROD il registro di TEST:** PROD non deve dipendere dal progetto TEST, né per disponibilità né per permessi.

**Controlli preliminari del rilascio PROD:**
- il commit del tag è contenuto in `main`;
- l'immagine con quello sha esiste su TEST;
- il rilascio TEST di quel commit è terminato con successo.

### 4. Approvazione per PROD

| Situazione | Come parte il rilascio PROD |
|---|---|
| **Oggi (#12 aperta)** | `workflow_dispatch` lanciato a mano **dal tag**. Il job fallisce se `github.ref` non è `refs/tags/v*`, e il WIF di PROD rifiuta comunque ogni altro ref |
| **Con Environments e approvatori disponibili** (#12, opzione a o b) | `push` del tag con environment `prod` e approvatore obbligatorio (la persona); deploy limitato ai tag `v*` |

In entrambi i casi nessuno applica Terraform né fa deploy su PROD dal proprio computer.

### 5. Smoke test

Dopo ogni deploy:
- `GET /health` con identity token (il servizio è privato), atteso `200`;
- quando #2 è fatta, una run di prova con `POST /runs` su un flusso di test, che deve arrivare a `completed`.

Se lo smoke test fallisce, il workflow fallisce e la persona riceve la notifica di GitHub. Il rollback è manuale (sezione 6): un rollback automatico sarebbe complessità in più, non necessaria a questo volume.

### 6. Rollback

| Modo | Quando | Come |
|---|---|---|
| **Rilancio del tag precedente** | Normale | Workflow PROD su `vX.Y.(Z-1)`: l'immagine è già su PROD, Terraform risulta senza modifiche e il deploy riporta il digest precedente |
| **Traffico alla revisione precedente** | Urgente | `gcloud run services update-traffic egm-mini-etl-api --to-revisions=<revisione>=100 --region=europe-west1`; poi va comunque rilanciato il tag giusto, perché il prossimo deploy riallinea tutto |

Un rollback **non annulla le modifiche all'infrastruttura né ai dati**. Le modifiche Terraform distruttive vanno separate in rilasci dedicati e annotate nella PR.

### 7. Variabili per ambiente

Ogni GitHub Environment (`test`, `prod`) contiene:
- `GCP_PROJECT_ID`
- `GCP_WORKLOAD_IDENTITY_PROVIDER`
- `GCP_TERRAFORM_PLAN_SA`
- `GCP_TERRAFORM_APPLY_SA`
- `GCP_DEPLOY_SA`
- `TF_STATE_BUCKET`
- `ALERT_EMAIL`, come **secret** e non come variabile (modifica del 2026-12-10, #21: il repository è pubblico e le variabili si leggono nei log)

Le stampa il bootstrap (ADR 0002). Se gli Environments non fossero disponibili sul piano attuale, si usano variabili di repository con prefisso `TEST_`/`PROD_` e il workflow sceglie il prefisso giusto.

## Conseguenze

| Issue | Cosa realizza |
|---|---|
| #10 | Rilascio TEST automatico: build una volta, apply, deploy per digest, smoke test |
| #11 | Rilascio PROD dal tag, promozione per digest, rollback, release |
| #12 | Decide se l'approvazione e la protezione di `main` diventano tecniche |
| #21 | Terraform nella pipeline (piano sulle PR, apply, derive) |
| #23 | Sezione "Rilascio" del README |

- Le repository variables usate oggi da `deploy.yml` (`GCP_PROJECT_ID`, `GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_DEPLOY_SERVICE_ACCOUNT`) passano alle variabili del GitHub Environment.
- **Rischio:** il rilascio TEST applica Terraform a ogni merge. Mitigazione: il piano è visibile sulla PR prima del merge, e la CI blocca il merge se il piano fallisce.
- **Rischio:** senza approvazione tecnica (#12 aperta), chiunque abbia accesso in scrittura al repository può creare un tag e avviare PROD. Oggi l'accesso in scrittura ce l'ha solo la persona.

## Fonti

Riferimenti: letta il 2026-12-07 solo la pagina GitHub sugli environments, le altre vanno verificate in implementazione.

- GitHub, deployment ed environments (regole di protezione, approvatori, restrizioni per branch e tag): https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments
- GitHub Actions con WIF su Google Cloud: https://github.com/google-github-actions/auth
- Cloud Run, rollback e gestione del traffico: https://cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration

Non verificati:
- la disponibilità di Environments e approvatori obbligatori su un repository privato con piano gratuito (la documentazione segnala limiti per piano; si verifica in #11 e #12);
- lo strumento di copia delle immagini tra progetti.
