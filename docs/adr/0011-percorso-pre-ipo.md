# ADR 0011 · Percorso Pre-IPO: coda in Supabase, job in bynca-etl, esiti e Snapshot sul database

- **Stato:** proposto il 2026-12-19. Decide la persona, dopo la riconciliazione con lo sviluppatore della web app.
- **Data:** 2026-12-19
- **Issue:** [#112](https://github.com/Bynca/bynca-etl/issues/112)
- **Rapporto con gli altri ADR:**
  - chiude il punto aperto GT-45 della specifica `onboarding-pre-ipo.md` del vademecum tecnico;
  - usa la pubblicazione attraverso lo schema `etl` (ADR 0005, punto 5; Bynca/bynca-fe#3) e la cascata con lo Snapshot costruito qui ([ADR 0010](0010-cascata-e-modello-ai.md));
  - il collettore resta senza cloud ([ADR 0007](0007-collettore-contratto-portabilita.md)).

## In breve

- **La web app non chiama mai l'ETL.** Si parlano solo attraverso il database Supabase della web app:
  - in **ingresso**, la coda `pre_ipo_onboarding` e i documenti nello storage, scritti dalla web app;
  - in **uscita**, l'azienda, i documenti collegati, le proposte di campo, la bozza dello Snapshot e l'esito della richiesta, scritti dall'ETL.
- **Il job gira in `bynca-etl`**, come un flusso nuovo `pre-ipo`: Scheduler, la sua coda e il registro delle run come gli altri. Lì ci sono già la lettura dei documenti, la cascata, Vertex AI e il monitoraggio.
- **Atomico per società:** o entra tutto quello che riguarda una richiesta, o niente, e la richiesta resta con il motivo.
- **Dopo l'onboarding lavorano le persone**, nella web app. L'EGA rivede le proposte e pubblica; il Master fa il controllo ex-post entro 48 ore. L'ETL non entra in questi passi.

```mermaid
flowchart LR
  EGA[EGA nella web app] -->|scheda + documenti| Q[(pre_ipo_onboarding<br/>coda)]
  EGA -->|file| ST[(storage Supabase)]
  SCH[Cloud Scheduler<br/>flusso pre-ipo] --> ETL[bynca-etl]
  ETL -->|prende le richieste| Q
  ETL -->|scarica| ST
  ETL --> COL[bynca-collettore<br/>lettura documenti + cascata]
  ETL --> SNAP[bozza Snapshot<br/>Vertex AI, ADR 0010]
  ETL -->|un lotto per società| AL[etl.applica_onboarding]
  AL --> DB[(azienda, documenti, proposte,<br/>bozza Snapshot, esito)]
  DB --> REV[EGA rivede e pubblica] --> EXP[Master: controllo ex-post 48 h]
```

## Contesto

- **Prodotto (13/12):** il censimento Pre-IPO passa tutto dalla web app. C'è una lista d'attesa, un archivio dei documenti e un'operazione programmata tutta o niente; gli stati sono `in attesa`, `in lavorazione`, `completata` e `da correggere`.
- **Tecnica (13/12):** la tabella `pre_ipo_onboarding` fa da coda, con presa `FOR UPDATE SKIP LOCKED`, tentativi e recupero delle righe ferme. La chiave è la partita IVA. Restavano aperti dove gira il job (GT-45), i nomi (GT-44), la frequenza (GT-46) e la lettura dei documenti (GT-47).
- **19/12:**
  - lo Snapshot lo costruisce `bynca-etl`, e i documenti riservati possono passare da un modello nel progetto GCP, in Europa (ADR 0010; funzionale #4);
  - la persona chiede che la web app non chiami l'ETL e riceva sempre sul database gli esiti con lo Snapshot generato.
- **Pubblicazione:** l'ETL scrive nel database della web app solo con `etl.applica_lotto` e il ruolo `etl_scrittore` (bynca-fe#3). La regola di oggi è «una classe per lotto», ma una società Pre-IPO entra con più classi insieme.

## Opzioni per il job

| | Opzione | Pro | Contro |
|---|---|---|---|
| **A** | **Flusso `pre-ipo` in `bynca-etl`**, che legge la coda in Supabase | Stesso registro, stessi ritentativi e stesso monitoraggio delle altre run. Lettura dei documenti, cascata e Vertex AI sono già qui. La web app non sa nulla dell'ETL | Serve un accesso dell'ETL alla coda e allo storage di Supabase. L'esito arriva al giro successivo del flusso, non subito |
| B | **Funzioni programmate in Supabase** (pg_cron ed Edge Functions) | Tutto dentro Supabase | Docling, la cascata e i modelli non girano lì. I limiti di tempo delle funzioni sono stretti. Sarebbe un secondo posto con job, log e ritentativi |
| C | **La web app chiama un endpoint dell'ETL** quando l'EGA carica | Esito più rapido | Va contro la regola della persona. Lega la web app alla disponibilità dell'ETL e ne espone l'endpoint. Doppia via di ingresso, perché la coda serve comunque ai ritentativi |

**Proposta: A.**

## Decisione proposta

1. **Confine.** Fra web app ed ETL c'è solo il database.
   - **La web app scrive:** le righe di `pre_ipo_onboarding` e i file nel bucket dei documenti Pre-IPO.
   - **L'ETL scrive:** solo attraverso le funzioni dello schema `etl`.
   - **Nessuna chiamata HTTP** fra i due.
2. **Flusso `pre-ipo`.**
   - È una riga nuova in `infra/terraform/flussi.tf`, con la sua coda e una run alla volta. Frequenza proposta: ogni 15 minuti in orario di lavoro; la decide il product owner (funzionale #33, GT-46).
   - Ogni giro è una run con la sua `run_key`. Una richiesta già completata non si rifà: la chiave è l'id della richiesta più le impronte dei documenti.
3. **Presa delle richieste.**
   - Un ruolo dedicato, proposto `etl_onboarding`, può solo eseguire due funzioni:
     - `etl.prendi_richieste(n)` prende fino a N righe `in_attesa` con `FOR UPDATE SKIP LOCKED`, le segna `in_lavorazione` e restituisce i percorsi e le impronte dei documenti;
     - `etl.rilascia_richiesta(id, errore)` registra un fallimento: aumenta i tentativi e, oltre la soglia, passa la riga a `da_correggere` con il motivo.
   - Le righe ferme in `in_lavorazione` oltre un tempo massimo tornano `in_attesa`: le riprende il giro successivo.
4. **Documenti.**
   - L'ETL scarica dallo storage solo i percorsi restituiti dalla funzione e controlla l'impronta. Un documento con l'impronta sbagliata ferma la richiesta come `da_correggere`.
   - L'accesso allo storage è un **punto da riconciliare**: una chiave di servizio limitata al bucket, oppure URL firmati e brevi generati da `prendi_richieste`. Proposta: gli URL firmati, così l'ETL non ha una chiave dello storage.
5. **Lavoro su una richiesta**, nella run:
   1. i documenti finiscono in `FILES_DIR`, sotto un percorso della run;
   2. un comando del collettore, proposto `pre-ipo`, legge i documenti con Docling e produce i campi candidati con confidenza ed evidenza, seguendo la cascata dell'ADR 0010;
   3. `bynca-etl` scrive la **bozza dello Snapshot** (5 blocchi Pre-IPO) con il modello AI. Se il modello è spento, la bozza resta vuota e lo si dice nell'esito: la società entra lo stesso, con le sole proposte;
   4. **un lotto per società**: azienda (chiave partita IVA), documenti collegati, proposte di campo, bozza dello Snapshot ed esito della richiesta.
6. **Un lotto atomico con più classi.** La regola «una classe per lotto» (bynca-fe#3) vale per i flussi Post-IPO. Per il Pre-IPO serve una funzione dedicata, proposta `etl.applica_onboarding(lotto)`, che in una transazione sola:
   - crea o aggiorna l'azienda;
   - collega i documenti;
   - scrive le proposte e la bozza;
   - segna la richiesta `completata` con `azienda_id`.

   Si scrive tutto o niente. Valgono le regole dell'ADR 0005: un lotto ripetuto si scarta, e ciò che l'EGA ha scritto o corretto non si sovrascrive.
7. **Dopo l'onboarding, solo persone, nella web app.**
   - L'EGA rivede le proposte (conferma, modifica, rifiuto), completa lo Snapshot e pubblica (bynca-fe#16, #17).
   - Il Master fa il controllo ex-post entro 48 ore (`validation_queue_item` con contesto `pre_ipo_ex_post`; funzionale #28).
   - Documenti nuovi caricati dopo l'onboarding: una **nuova richiesta di tipo aggiornamento** nella stessa coda. Produce proposte nuove e una nuova versione della bozza, senza toccare le scelte dell'EGA.
8. **Chiavi.**
   - La Pre-IPO ha come chiave la partita IVA; alla quotazione acquista l'ISIN e tiene lo stesso uuid.
   - Il collegamento lo fa il flusso `giornaliero` quando `lista-egm` trova una società nuova con la stessa partita IVA. È un **punto da riconciliare**: la fonte deve darci la partita IVA.
9. **Riservatezza.**
   - I documenti Pre-IPO possono passare dal modello nel progetto GCP, in Europa (funzionale #4).
   - Le copie in `FILES_DIR` (bucket GCS) seguono la conservazione del bucket; quanto tenerle è un punto da decidere.
   - I documenti non vanno mai nei log né nel monitoraggio, dove finiscono solo gli id e le impronte.
10. **Monitoraggio.** Le run `pre-ipo` si vedono in `bynca-controllo` come le altre. La web app mostra all'EGA solo lo stato della sua richiesta, dalla tabella.

## Da riconciliare con lo sviluppatore della web app

Issue in bynca-fe, collegata alla #112.

| # | Punto |
|---|---|
| R1 | Nomi definitivi di tabella, colonne, stati, bucket e percorsi (GT-44), e il loro allineamento con lo schema di oggi (`deals`, `deal_field_proposals`, `snapshot_generations`) |
| R2 | Come l'ETL accede allo storage: URL firmati o chiave limitata |
| R3 | `etl.applica_onboarding` con più classi, accanto ad `applica_lotto` (una classe) |
| R4 | Richieste di aggiornamento (documenti nuovi dopo l'onboarding) e versioni della bozza |
| R5 | Cosa vede l'EGA in ogni stato, e chi viene avvisato dell'esito (funzionale #33) |
| R6 | Passaggio da Pre-IPO a quotata: partita IVA → ISIN, stesso uuid |

## Conseguenze

- Il percorso Pre-IPO ha un solo motore, `bynca-etl`, e un solo canale, il database. La web app resta semplice: scrive la richiesta e legge l'esito.
- Lo schema `etl` cresce con due funzioni per la coda (`prendi_richieste`, `rilascia_richiesta`) e una di pubblicazione con più classi (`applica_onboarding`).
- Il collettore guadagna un comando `pre-ipo`, cioè la lettura dei documenti caricati: è una versione MINOR (ADR 0009).
- L'esito arriva entro un giro del flusso, non subito.

## Come si torna indietro

- Il flusso `pre-ipo` si spegne togliendo la sua riga in `flussi.tf`. Le richieste restano `in_attesa` nella coda e nessun dato si perde.
- Si può passare all'opzione B senza toccare la web app: la coda e le funzioni dello schema `etl` restano le stesse, cambia solo chi le chiama.
