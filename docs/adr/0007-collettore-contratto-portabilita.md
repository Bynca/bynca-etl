# ADR 0007 · Collettore in un repo dedicato, con un contratto che non dipende dal cloud

- **Stato:** accettato il 2026-12-18, approvazione su [#89](https://github.com/Bynca/bynca-etl/pull/89) (proposto il 2026-12-15)
- **Data:** 2026-12-15
- **Issue:** [#88](https://github.com/Bynca/bynca-etl/issues/88)
- **Rapporto con gli altri ADR:** completa l'[ADR 0005](0005-idempotenza-load-store-dati.md) (raccolta e caricamento separati, archivio come cartella), che resta valido, tranne in un punto: lo stato della raccolta fra le run (`raccolta_documenti`, `raccolta_siti_ir`, `raccolta_decisioni`, §6 e §7 dell'ADR 0005) sta in file nella cartella, non su Firestore. `runs`, `pubblicato` e `lotti` restano su Firestore come dice l'ADR 0005. Non tocca l'[ADR 0001](0001-coda-store-worker-gcp.md): lancio, coda e registro delle run restano quelli.

## In breve

- Il collettore di produzione vive in un **repo privato a parte**, `Bynca/bynca-collettore`, ed entra in `bynca-etl` come **libreria**.
- Il collettore **non conosce il cloud**: riceve una richiesta, scrive file in una cartella, legge i segreti dall'ambiente, scrive log su stdout, alza errori classificati.
- Tutto quello che è di Google (Scheduler, Cloud Tasks, Firestore, bucket, Secret Manager, alert) resta in `bynca-etl`, dietro le porte che esistono già.
- Il lavoro è diviso in **comandi per tipo di lavoro, ognuno al massimo 10 minuti**.

## Contesto

- Il collettore lo sviluppa la persona in un repo personale. Oggi gira dal Mac con `uv run` e, monolitico, arriva a **40 minuti** per una run completa.
- `bynca-etl` oggi raccoglie dati simulati (`src/etl/domain/simulation.py`): il collettore ne prende il posto.
- `bynca-etl` è **pubblico**; la business logic del collettore deve restare privata.
- Il 13/12/2026 Google ha bloccato l'account GCP di TEST. Il blocco non dipende dal collettore, ma ha mostrato il rischio: se il collettore conoscesse GCP, cambiare cloud vorrebbe dire riscriverlo.
- Un task di Cloud Tasks ha una scadenza massima di 30 minuti (ADR 0001): una run da 40 minuti non ci sta.

### Decisioni della persona (2026-12-15)

| Tema | Decisione |
|---|---|
| Dove sta il codice | repo nuovo nell'organizzazione Bynca, collettore di produzione; l'archetipo lo crea Claude, la business logic la riporta la persona |
| Durata | comandi diversi per tipo di lavoro, ognuno **al massimo 10 minuti** |

## Opzioni

| Opzione | Come | Lock-in | Costo e complessità | Esito |
|---|---|---|---|---|
| **A. Libreria** | `bynca-collettore` è un pacchetto Python; `bynca-etl` lo installa da GitHub (repo privato, token in CI) e lo chiama dentro il task | nessuno, se il collettore non importa SDK di cloud | un'immagine sola, nessun servizio in più | **scelta** |
| B. Container separato | `bynca-collettore` ha la sua immagine; `bynca-etl` lancia un Cloud Run job | nessuno | due immagini, due rilasci, un job in più da lanciare e seguire | di riserva: se le librerie del collettore non convivono con quelle di `bynca-etl`, o se un comando supera i 10 minuti |
| C. Codice copiato in `bynca-etl` | la business logic entra nel repo pubblico | nessuno | il più semplice | scartata: `bynca-etl` è pubblico |

## Decisione

### 1. Il contratto del collettore

| # | Tema | Regola |
|---|---|---|
| 1 | **Ingresso** | Una funzione, `esegui(richiesta) -> esito`, e la stessa cosa da riga di comando. La richiesta (pydantic) porta `run_key`, `correlation_id`, `comando`, `slot` (UTC), elenco società opzionale, tetti di spesa. Il collettore non legge l'orologio per decidere cosa fare: usa lo slot |
| 2 | **Comandi** | Un registro di comandi, uno per tipo di lavoro (prezzi, comunicati, giornaliero, mensile…, #41). Ogni comando sta sotto i 10 minuti; la durata finisce nell'esito e nei log |
| 3 | **File** | Il collettore scrive solo nella cartella `FILES_DIR` (ADR 0005). Ogni file si scrive in un temporaneo e poi si rinomina; un file ha un solo scrittore |
| 4 | **Uscita** | Per ogni run, un **manifest scritto per ultimo** in `run/<comando>/<run_key>/manifest.json`, con l'elenco dei file prodotti e la loro impronta SHA-256. Lo stesso `run_key` produce le stesse chiavi. Il caricamento (`<flusso>-load`) legge il manifest |
| 5 | **Stato fra run** | In file nella cartella (registro dei documenti, cache delle decisioni, memoria dei siti IR), **non nel database Firestore `crawler`**. Se un giorno serve un archivio chiave-valore, entra come interfaccia del collettore con l'adattatore in `bynca-etl` |
| 6 | **Modelli** | Il collettore chiama un'interfaccia di decisione, scelta da configurazione (`DECISIONI_FORNITORE`), con un tetto di spesa per run. Oggi il fornitore è Jev via TypeSafe (`jev`). *Modifica del 2026-12-18:* Gemini Decision non è più un secondo fornitore (INF-T19 scartata); un fornitore nuovo entra solo come adattatore dietro la stessa interfaccia, mai dal dominio. *Precisazione del 2026-12-19:* i modelli non escono dal progetto. La cascata regole → modello decisionale → modello AI resta, con il modello AI spento: dove sta la sua chiamata lo decide l'[ADR 0010](0010-cascata-e-modello-ai.md) |
| 7 | **Segreti e configurazione** | Solo variabili d'ambiente con nomi fissi, maiuscoli e con il trattino basso (`CRAWL4AI_API_KEY`, `TYPESAFE_API_KEY`, `DECISIONI_FORNITORE`…; l'elenco è nel `.env.example` del collettore). Su GCP le valorizza Cloud Run da Secret Manager |
| 8 | **Log** | JSON su stdout con `severity`, `run_key`, `correlation_id`, `comando`. Nessuna libreria di Cloud Logging. Gli eventi `run.*` li scrive `bynca-etl`, non il collettore |
| 9 | **Errori** | `ErroreTemporaneo` (si ritenta), `DatoNonValido` (si ferma), `BudgetSuperato` (si ferma e avvisa), `ErroreConfigurazione` (si ferma). I ritentativi li fa la coda, non il collettore |
| 10 | **Nessun SDK di cloud** | Un test nel collettore fallisce se il codice importa `google.cloud`, `boto3` o `azure` |

### 2. Come si incastra

> **Nota del 2026-12-19, trasformatore e contratto dei dati.** Il contratto dei **dati** del collettore è `egm-collettore/2.2`, con un JSON Schema per collezione, nel collettore stesso ([bynca-collettore#14](https://github.com/Bynca/bynca-collettore/issues/14)). Il **trasformatore**, cioè il passaggio da quei file al lotto per `etl.applica_lotto` con i nomi delle colonne della web app, sta in `bynca-etl`, nel caricamento `<flusso>-load` (#69). Il collettore non conosce lo schema della web app.

```mermaid
flowchart LR
  S[Cloud Scheduler] --> Q[Cloud Tasks<br/>etl-flusso]
  Q --> R[bynca-etl<br/>task di raccolta]
  R -- richiesta --> C[bynca-collettore<br/>comando]
  C -- file + manifest --> F[(FILES_DIR<br/>bucket montato)]
  R -- run_key --> L[Cloud Tasks<br/>etl-load]
  L --> D[bynca-etl<br/>caricamento]
  D -- legge il manifest --> F
  D --> P[(Supabase webapp)]
  R -. stato della run .-> W[(Firestore runs)]
```

### 3. Che cosa resta legato a GCP

| Pezzo | Dove | Se si cambia cloud |
|---|---|---|
| Lancio a orario e coda | `bynca-etl`, `TaskQueuePort` | nuovo adattatore + Terraform |
| Registro delle run | `bynca-etl`, `RunLedgerPort` | nuovo adattatore (per esempio Postgres) |
| Archivio | bucket montato come cartella | la stessa cartella da S3 o Blob montati |
| Segreti | Secret Manager → variabili d'ambiente | il servizio equivalente, stessi nomi |
| Alert, dashboard, cronistoria | Terraform + Cloud Monitoring | da rifare: è il costo vero di un trasloco, ma non tocca il collettore |
| Destinazione finale | Supabase, già fuori da GCP | niente |

## Conseguenze

- Il collettore si prova tutto in locale, con una cartella temporanea, senza GCP né Supabase.
- La business logic resta privata; `bynca-etl` resta pubblico.
- La CI di `bynca-etl` ha bisogno di una credenziale in sola lettura per installare il repo privato: versioni e accesso con deploy key sono decisi nell'[ADR 0009](0009-versioni-collettore.md).
- Il database Firestore `crawler` (#60) non serve più al collettore: si decide se toglierlo quando il collettore è collegato.
- Il repo privato di un'organizzazione gratuita non ha la protezione del ramo `main`: lì si lavora per PR per regola, non per obbligo tecnico.

## Come si torna indietro

- **Da A a B** (container separato): il contratto non cambia; cambia solo chi lancia il comando, un Cloud Run job al posto della chiamata nel task.
- **Abbandonare il repo dedicato**: si copia il pacchetto in un repo privato qualsiasi; `bynca-etl` cambia solo la riga della dipendenza.
