# bynca-etl

[![CI](https://github.com/Bynca/bynca-etl/actions/workflows/ci.yml/badge.svg)](https://github.com/Bynca/bynca-etl/actions/workflows/ci.yml)

Raccoglie ogni 15 minuti i dati sulle società EGM, li normalizza e li salva senza duplicati. Python 3.13 e FastAPI su Google Cloud Run.

```mermaid
flowchart LR
  S[Cloud Scheduler<br/>ogni 15 minuti] --> A[Cloud Run]
  A -- crea task --> Q[Cloud Tasks<br/>uno alla volta]
  Q --> E[extract → transform → load]
  A -. stato della run .-> F[(Firestore)]
  E -. esito .-> F
```

## Cosa vuoi fare?

| Voglio… | Vai a |
|---|---|
| provarlo sul mio computer | [Avvio rapido](#avvio-rapido), poi [Sviluppo in locale](docs/sviluppo.md) |
| capire cosa gira e quando, o cambiare un orario | [Flussi](docs/flussi.md) |
| capire com'è fatto dentro | [Architettura](docs/architettura.md) |
| vedere se va tutto bene | [Osservabilità](docs/osservabilita.md) |
| vedere tutto in una dashboard sul mio computer, o far proporre miglioramenti al curator | [bynca-controllo](https://github.com/Bynca/bynca-controllo), privato ([ADR 0008](docs/adr/0008-controllo-e-curator.md)) |
| costruire l'app di monitoraggio | [Monitoraggio su Supabase](docs/monitoraggio-supabase.md) |
| **capire un'email di alert** | [Runbook](docs/runbook.md) |
| cambiare l'infrastruttura o fare un deploy | [Ambienti e rilascio](docs/ambienti-e-rilascio.md) |
| proporre una modifica | [Contribuire](CONTRIBUTING.md) |
| sapere perché è fatto così | [Decisioni](#decisioni) |
| sapere cosa è cambiato | [Changelog](CHANGELOG.md) |

## Avvio rapido

Serve solo [uv](https://docs.astral.sh/uv/).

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
| 🚧 Collettore collegato: `main` raccoglie con [bynca-collettore](https://github.com/Bynca/bynca-collettore) (comando di prova), gli altri flussi sono ancora simulati | [ADR 0007](docs/adr/0007-collettore-contratto-portabilita.md), [Sviluppo](docs/sviluppo.md#il-collettore), #98, #41, #68, #69 |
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
