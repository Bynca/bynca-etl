# bynca-etl

[![CI](https://github.com/Bynca/bynca-etl/actions/workflows/ci.yml/badge.svg)](https://github.com/Bynca/bynca-etl/actions/workflows/ci.yml)

Fa girare la raccolta dei dati sulle società EGM. Si occupa di:
- lanciare le run a orario e metterle in coda;
- tenere il registro delle run;
- archiviare i file;
- caricare i dati senza duplicati;
- mandare gli alert e copiare il monitoraggio.

La raccolta vera la fa [`bynca-collettore`](https://github.com/Bynca/bynca-collettore), installato come libreria. Python 3.13 e FastAPI su Google Cloud Run.

```mermaid
flowchart LR
  S[Cloud Scheduler] --> A[Cloud Run<br/>bynca-etl]
  A -- crea task --> Q[Cloud Tasks<br/>una coda per flusso]
  Q --> C[raccolta<br/>bynca-collettore]
  C -- file + manifest --> B[(archivio<br/>bucket)]
  B --> L[caricamento]
  A -. stato della run .-> F[(Firestore)]
  A -. ogni 10 minuti .-> M[(Supabase<br/>monitoraggio)]
  M --> D[bynca-controllo<br/>sul tuo computer]
```

## I repository

| Repository | Cosa fa | Visibilità |
|---|---|---|
| **bynca-etl** (questo) | lancio a orario, coda, registro delle run, archivio, caricamento, alert, monitoraggio, infrastruttura GCP in Terraform | pubblico |
| [bynca-collettore](https://github.com/Bynca/bynca-collettore) | la raccolta: comandi brevi, file e manifest, nessun cloud ([ADR 0007](docs/adr/0007-collettore-contratto-portabilita.md)); esce in versioni ([ADR 0009](docs/adr/0009-versioni-collettore.md)) | privato |
| [bynca-controllo](https://github.com/Bynca/bynca-controllo) | dashboard sul tuo computer e curator, leggono il monitoraggio ([ADR 0008](docs/adr/0008-controllo-e-curator.md)) | privato |
| [bynca-fe](https://github.com/Bynca/bynca-fe) | la web app: interfaccia per EGA, Master e investitori, su Supabase | privato |
| [vademecum-tecnico](https://github.com/Bynca/vademecum-tecnico) | come si costruisce Bynca: architettura, convenzioni, specifiche | privato |
| [vademecum-funzionale](https://github.com/Bynca/vademecum-funzionale) | cosa fa Bynca, per chi e con quali regole | privato |

## Cosa vuoi fare?

| Voglio… | Vai a |
|---|---|
| provarlo sul mio computer | [Avvio rapido](#avvio-rapido), poi [Sviluppo in locale](docs/sviluppo.md) |
| capire cosa gira e quando, o cambiare un orario | [Flussi](docs/flussi.md) |
| capire com'è fatto dentro | [Architettura](docs/architettura.md) |
| vedere se va tutto bene | [Osservabilità](docs/osservabilita.md) |
| vedere tutto in una dashboard sul mio computer, o far proporre miglioramenti al curator | [bynca-controllo](https://github.com/Bynca/bynca-controllo), privato ([ADR 0008](docs/adr/0008-controllo-e-curator.md)) |
| leggere il monitoraggio su Supabase, o installare e aggiornare il suo schema | [Monitoraggio su Supabase](docs/monitoraggio-supabase.md) |
| **capire un'email di alert** | [Runbook](docs/runbook.md) |
| cambiare l'infrastruttura o fare un deploy | [Ambienti e rilascio](docs/ambienti-e-rilascio.md) |
| proporre una modifica | [Contribuire](CONTRIBUTING.md) |
| sapere perché è fatto così | [Decisioni](#decisioni) |
| sapere cosa è cambiato | [Changelog](CHANGELOG.md) |

## Avvio rapido

Serve [uv](https://docs.astral.sh/uv/). `uv sync` installa anche `bynca-collettore`, che è privato: serve l'accesso all'organizzazione Bynca, per esempio dopo `gh auth setup-git` ([Il collettore](docs/sviluppo.md#il-collettore)).

```bash
git clone https://github.com/Bynca/bynca-etl.git && cd bynca-etl
uv sync && cp .env.example .env
uv run pytest
uv run uvicorn etl.api:app --app-dir src --reload    # poi: curl localhost:8000/health
```

## A che punto siamo

| | |
|---|---|
| ✅ Run in serie, senza doppioni | [ADR 0001](docs/adr/0001-coda-store-worker-gcp.md) |
| ✅ Dashboard, 7 alert via email, errori raggruppati | [Osservabilità](docs/osservabilita.md) |
| ✅ Dopo ogni merge, infrastruttura e applicazione si aggiornano da sole su TEST | [Ambienti e rilascio](docs/ambienti-e-rilascio.md#rilascio) |
| ✅ Cronistoria delle run per 10 anni, archivio dei file pronto per il collettore | [Osservabilità](docs/osservabilita.md#cronistoria-delle-run), [Architettura](docs/architettura.md) |
| ✅ Copia giornaliera di Firestore, ripristino provato | [Runbook](docs/runbook.md#ripristino-di-firestore) |
| ✅ Stato delle run su Supabase ogni 10 minuti, anche senza login su GCP | [Monitoraggio su Supabase](docs/monitoraggio-supabase.md) |
| ✅ Collettore collegato alla versione `v0.1.0`: `main` raccoglie con il comando di prova; la versione si vede in `/health` e negli eventi | [ADR 0007](docs/adr/0007-collettore-contratto-portabilita.md), [ADR 0009](docs/adr/0009-versioni-collettore.md), [Sviluppo](docs/sviluppo.md#il-collettore) |
| ✅ Script SQL idempotenti: installare o aggiornare uno schema vuol dire rieseguire lo script | [Aggiornare lo schema](docs/monitoraggio-supabase.md#aggiornare-lo-schema) |
| 🚧 Comandi veri del collettore (prima `lista-egm`), caricamento nel database della webapp; gli altri flussi sono ancora simulati | #41, #68, #69 |
| 🚧 Un solo ambiente, TEST | #8, #9 |

## Decisioni

| ADR | Titolo | Stato |
|---|---|---|
| [0001](docs/adr/0001-coda-store-worker-gcp.md) | Lancio, serializzazione ed esecuzione delle run su GCP | Accettato (#1) |
| [0002](docs/adr/0002-ambienti-infrastruttura-come-codice.md) | Ambienti e infrastruttura come codice | Accettato (#17) |
| [0003](docs/adr/0003-rilascio-ci-cd.md) | Rilascio CI/CD | Accettato (#18) |
| [0004](docs/adr/0004-osservabilita-monitoraggio.md) | Osservabilità e monitoraggio | Accettato (#19) |
| [0005](docs/adr/0005-idempotenza-load-store-dati.md) | Persistenza su GCP, idempotenza e pubblicazione a delta verso Supabase | Accettato (#22) |
| [0006](docs/adr/0006-monitoraggio-su-supabase.md) | Monitoraggio delle run su un Supabase dedicato | Accettato (#84) |
| [0007](docs/adr/0007-collettore-contratto-portabilita.md) | Collettore in un repo dedicato, con un contratto che non dipende dal cloud | Accettato (#88) |
| [0008](docs/adr/0008-controllo-e-curator.md) | Dashboard di controllo e agente curator, in locale e slegati dal cloud | Accettato (#90) |
| [0009](docs/adr/0009-versioni-collettore.md) | Versioni del collettore: tag, deploy key e versione visibile in ogni ambiente | Accettato (#98) |
| [0010](docs/adr/0010-cascata-e-modello-ai.md) | Cascata regole → modello decisionale → modello AI, e dove si chiama il modello AI | Accettato (#107) |
| [0011](docs/adr/0011-percorso-pre-ipo.md) | Percorso Pre-IPO: coda in Supabase, job in bynca-etl, esiti e Snapshot sul database | Proposto (#112) |
