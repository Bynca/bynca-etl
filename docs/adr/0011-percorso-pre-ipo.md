# ADR 0011 · Percorso Pre-IPO: coda in Supabase, job in bynca-etl, esiti e Snapshot sul database

- **Stato:** proposto il 2026-12-19. Decide la persona, dopo la riconciliazione con lo sviluppatore della web app ([Bynca/bynca-fe#50](https://github.com/Bynca/bynca-fe/issues/50)).
- **Data:** 2026-12-19, aggiornato lo stesso giorno con la decisione «l'EGA crea in bozza, l'ETL completa».
- **Issue:** [#112](https://github.com/Bynca/bynca-etl/issues/112)
- **Nome:** è l'ADR 0011 **di bynca-etl**. Il vademecum tecnico ha un suo ADR 0011 diverso («architettura a tre livelli»).
- **Rapporto con gli altri ADR:**
  - chiude il punto aperto GT-45 della specifica `onboarding-pre-ipo.md` del vademecum tecnico;
  - usa la pubblicazione attraverso lo schema `etl` (ADR 0005, punto 5; Bynca/bynca-fe#3) e la cascata con lo Snapshot costruito qui ([ADR 0010](0010-cascata-e-modello-ai.md));
  - il collettore resta senza cloud ([ADR 0007](0007-collettore-contratto-portabilita.md)).

## In breve

- **L'EGA crea la società e il deal in bozza** nella web app, con il backend Node (`lib/data/ega-writes.ts`: `bynca.ega_create_company` per la società, poi l'inserimento in `bynca.deals`), che esiste già. Il deal in bozza non è visibile agli investitori. Poi la web app mette una **richiesta nella coda** `pre_ipo_onboarding`, con l'id del deal, e i documenti nello storage.
- **La web app non chiama mai l'ETL.** Si parlano solo attraverso il database Supabase della web app:
  - in **ingresso**, la coda e i documenti, scritti dalla web app;
  - in **uscita**, i documenti collegati, le proposte di campo, la bozza dello Snapshot e l'esito della richiesta, scritti dall'ETL.
- **L'ETL completa, non crea:** non crea né la società né il deal.
- **Il job gira in `bynca-etl`**, come un flusso nuovo `pre-ipo`: Scheduler, la sua coda e il registro delle run come gli altri. Lì ci sono già la lettura dei documenti, la cascata, Vertex AI e il monitoraggio.
- **Atomico per richiesta:** o entra tutto quello che riguarda una richiesta, o niente, e la richiesta resta con il motivo.
- **Dopo l'onboarding lavorano le persone**, nella web app. L'EGA rivede le proposte e pubblica; il Master fa il controllo ex-post entro 48 ore. L'ETL non entra in questi passi.

```mermaid
flowchart LR
  EGA[EGA nella web app] -->|backend Node| DEAL[(società + deal in bozza)]
  EGA -->|richiesta con id del deal| Q[(pre_ipo_onboarding<br/>coda)]
  EGA -->|file| ST[(storage Supabase)]
  SCH[Cloud Scheduler<br/>flusso pre-ipo] --> ETL[bynca-etl]
  ETL -->|prende le richieste| Q
  ETL -->|link firmati dalla Edge Function| ST
  ETL --> COL[bynca-collettore<br/>comando pre-ipo: lettura documenti + cascata]
  ETL --> SNAP[bozza Snapshot<br/>Vertex AI, ADR 0010]
  ETL -->|un lotto per richiesta| AL[funzione di completamento<br/>da riconciliare, R3]
  AL --> DB[(documenti collegati, proposte,<br/>bozza Snapshot, esito)]
  DEAL --> REV
  DB --> REV[EGA rivede e pubblica] --> EXP[Master: controllo ex-post 48 h]
```

## Contesto

- **Prodotto (13/12):** il censimento Pre-IPO passa tutto dalla web app. C'è una lista d'attesa, un archivio dei documenti e un'operazione programmata tutta o niente; gli stati sono `in attesa`, `in lavorazione`, `completata` e `da correggere`.
- **Tecnica (13/12):** la tabella `pre_ipo_onboarding` fa da coda, con presa `FOR UPDATE SKIP LOCKED`, tentativi e recupero delle righe ferme. Restavano aperti dove gira il job (GT-45), i nomi (GT-44), la frequenza (GT-46) e la lettura dei documenti (GT-47).
- **19/12:**
  - lo Snapshot lo costruisce `bynca-etl`, e i documenti riservati possono passare da un modello nel progetto GCP, in Europa (ADR 0010; funzionale #4);
  - la persona chiede che la web app non chiami l'ETL e riceva sempre sul database gli esiti con lo Snapshot generato;
  - la persona decide che **l'EGA crea la società e il deal in bozza** e **l'ETL completa**.
- **Pubblicazione:** l'ETL scrive nel database della web app solo attraverso le funzioni dello schema `etl` (bynca-fe#3). La regola di oggi è «una classe per lotto», ma una richiesta Pre-IPO porta più classi insieme.

## Opzioni per il job

| | Opzione | Pro | Contro |
|---|---|---|---|
| **A** | **Flusso `pre-ipo` in `bynca-etl`**, che legge la coda in Supabase | Stesso registro, stessi ritentativi e stesso monitoraggio delle altre run. Lettura dei documenti, cascata e Vertex AI sono già qui. La web app non sa nulla dell'ETL | Serve un accesso dell'ETL alla coda e allo storage di Supabase. L'esito arriva al giro successivo del flusso, non subito |
| B | **Funzioni programmate in Supabase** (pg_cron ed Edge Functions) | Tutto dentro Supabase | Docling, la cascata e i modelli non girano lì. I limiti di tempo delle funzioni sono stretti. Sarebbe un secondo posto con job, log e ritentativi |
| C | **La web app chiama un endpoint dell'ETL** quando l'EGA carica | Esito più rapido | Va contro la regola della persona. Lega la web app alla disponibilità dell'ETL e ne espone l'endpoint. Doppia via di ingresso, perché la coda serve comunque ai ritentativi |

**Proposta: A.**

## Decisione proposta

1. **Confine.** Fra web app ed ETL c'è solo il database.
   - **Principio (persona, 19/12):** i flussi di gestione dell'EGA e del Master li fa interamente la web app, con il frontend React e il suo backend Node. Su GCP (collettore, OCR, ETL) si fanno, in modo disaccoppiato, analisi, integrazione, aggregazione e valutazione dei dati. Il punto d'incontro è sempre il database: web app e backend Python si parlano **in modo asincrono attraverso tabelle**.
   - **La web app scrive:** la società e il deal in bozza (backend Node: `bynca.ega_create_company` e inserimento in `bynca.deals`), le richieste in `pre_ipo_onboarding` e i file nel bucket dei documenti Pre-IPO.
   - **L'ETL scrive:** solo attraverso le funzioni dello schema `etl`.
   - **L'ETL non chiama mai la web app.** Usa il database e, solo per scaricare i documenti, una Edge Function di Supabase che firma i link (punto 4, da dettagliare).
2. **Flusso `pre-ipo`.**
   - È una riga nuova in `infra/terraform/flussi.tf`, con la sua coda e una run alla volta. Frequenza proposta: ogni 15 minuti in orario di lavoro; la decide il product owner (funzionale #33, GT-46).
   - Ogni giro è una run con la sua `run_key`. Una richiesta già completata non si rifà: la chiave è l'id della richiesta più le impronte dei documenti.
3. **La coda e la presa delle richieste.**
   - **Più richieste per deal**, con un **tipo**: `onboarding` (la prima) o `aggiornamento` (documenti nuovi, oppure bozza da rigenerare). **Nessuna unicità sulla partita IVA**: un deal ha una sola richiesta aperta alla volta.
   - I documenti di una richiesta sono **righe di `deal_documents`** (Bynca/bynca-fe#16), non una copia dei percorsi: la coda rimanda ai loro id.
   - Un ruolo dedicato, proposto `etl_onboarding`, può solo eseguire due funzioni:
     - `etl.prendi_richieste(n)` prende fino a N righe `in_attesa` con `FOR UPDATE SKIP LOCKED`, le segna `in_lavorazione` e restituisce l'id del deal, il tipo e i documenti con percorso e impronta;
     - `etl.rilascia_richiesta(id, errore)` registra un fallimento: aumenta i tentativi e, oltre la soglia, passa la riga a `da_correggere` con il motivo.
   - Le righe ferme in `in_lavorazione` oltre un tempo massimo tornano `in_attesa`: le riprende il giro successivo.
4. **Documenti.**
   - L'ETL scarica dallo storage solo i documenti restituiti da `prendi_richieste` e controlla l'impronta. Un documento con l'impronta sbagliata ferma la richiesta come `da_correggere`.
   - **Accesso allo storage, proposta da riconciliare (R2):** Supabase firma i link con l'API dello storage, non da SQL, e la chiave di servizio vale per tutto il progetto, non per un bucket. Proposta della persona: una **Edge Function** chiamata dall'ETL con un segreto suo, che firma link brevi **solo per i documenti delle richieste `in_lavorazione`**. L'ETL non ha la chiave dello storage.
   - **Da dettagliare in Bynca/bynca-fe#50, prima di decidere:**
     - **implementazione:** dove sta il codice, come controlla che il documento appartenga a una richiesta `in_lavorazione`, durata dei link, segreto e sua rotazione, log senza contenuti;
     - **ruolo:** è l'unico punto in cui il backend Python chiama qualcosa via HTTP; va detto chi la possiede (lato web app) e cosa succede se non risponde (la richiesta resta `in_lavorazione` e torna `in_attesa` col recupero delle righe ferme);
     - **fondamenti della scelta** rispetto alle alternative: (i) **firma dal backend Node scritta in una tabella**, tutto asincrono e senza HTTP fra i due lati, ma con un giro di flusso in più; (ii) **chiave di servizio** nel Secret Manager, semplice ma valida per tutto il progetto.
5. **Lavoro su una richiesta**, nella run:
   1. i documenti finiscono in `FILES_DIR`, sotto un percorso della run;
   2. un comando del collettore, proposto `pre-ipo`, legge i documenti con Docling e produce i campi candidati con confidenza ed evidenza, seguendo la cascata dell'ADR 0010;
   3. `bynca-etl` scrive la **bozza dello Snapshot** (5 blocchi Pre-IPO) con il modello AI. **Se il modello è spento**, la bozza resta vuota e lo si dice nell'esito: la richiesta si completa lo stesso, con le sole proposte. Quando il modello si accende, il flusso crea per quei deal una richiesta di tipo `aggiornamento` che genera la bozza (criterio in [#109](https://github.com/Bynca/bynca-etl/issues/109));
   4. **un lotto per richiesta**, con chiave l'**id del deal**: documenti collegati, proposte di campo, bozza dello Snapshot ed esito. Il lotto **non crea** la società né il deal.
6. **Un lotto atomico con più classi: punto da riconciliare (R3).** C'è una contraddizione aperta:
   - qui serve che documenti, proposte, bozza ed esito entrino insieme;
   - i commenti del 19/12 in Bynca/bynca-fe#16 e Bynca/bynca-fe#18 dicono invece che proposte e generazioni sono «classi nuove di `applica_lotto`», cioè una classe per lotto.

   Le due opzioni:
   - **(a)** una funzione dedicata, proposta `etl.applica_onboarding(lotto)`, che in una transazione sola completa il deal con tutte le classi e segna la richiesta `completata`;
   - **(b)** più lotti a una classe attraverso `applica_lotto`, con l'**esito scritto per ultimo**: la richiesta diventa `completata` solo dopo che tutti i lotti sono entrati.

   In tutti e due i casi valgono le regole dell'ADR 0005: un lotto ripetuto si scarta, e ciò che l'EGA ha scritto o corretto non si sovrascrive. Si decide in Bynca/bynca-fe#50.
7. **Dopo l'onboarding, solo persone, nella web app.**
   - L'EGA rivede le proposte (conferma, modifica, rifiuto), completa lo Snapshot e pubblica (bynca-fe#16, #17, #19).
   - Il Master fa il controllo ex-post entro 48 ore; cosa succede oltre le 48 ore è la domanda funzionale #13.
   - **Nomi da riconciliare:** il vademecum tecnico parla di `validation_queue_item` e `snapshot`; il database della web app ha `tasks`, `version_reviews` e `snapshot_versions`. Si allineano in Bynca/bynca-fe#50.
   - Documenti nuovi caricati dopo l'onboarding: una **richiesta di tipo `aggiornamento`** nella stessa coda. Produce proposte nuove e una nuova versione della bozza, senza toccare le scelte dell'EGA.
8. **Chiavi.**
   - Nella coda e nei lotti Pre-IPO la chiave è l'**id del deal**; la società ha come chiave la partita IVA.
   - Alla quotazione la società acquista l'ISIN e tiene lo stesso uuid. `etl.applica_lotto` aggancia l'ISIN alla società con la stessa partita IVA **solo se il lotto della quotata porta anche `vat_number`**. Il comando `lista-egm` del collettore deve quindi portare la partita IVA, quando la fonte ce l'ha (Bynca/bynca-collettore#10).
9. **Riservatezza.**
   - I documenti Pre-IPO possono passare dal modello nel progetto GCP, in Europa (funzionale #4).
   - Le copie in `FILES_DIR` (bucket GCS) seguono la conservazione del bucket; quanto tenerle è un punto da decidere.
   - I documenti non vanno mai nei log né nel monitoraggio, dove finiscono solo gli id e le impronte.
10. **Monitoraggio.** Le run `pre-ipo` si vedono in `bynca-controllo` come le altre. La web app mostra all'EGA solo lo stato della sua richiesta, dalla tabella.

## Da riconciliare con lo sviluppatore della web app

In [Bynca/bynca-fe#50](https://github.com/Bynca/bynca-fe/issues/50).

| # | Punto |
|---|---|
| R1 | Nomi definitivi di tabella, colonne, stati, bucket e percorsi (GT-44); più richieste per deal con il tipo `onboarding` o `aggiornamento`; documenti come righe di `deal_documents`; allineamento con lo schema di oggi (`deals`, `deal_documents`, `tasks`, `version_reviews`, `snapshot_versions`) e con quelle in arrivo (`deal_field_proposals`, `snapshot_generations`) |
| R2 | Accesso dell'ETL allo storage: la Edge Function di firma proposta al punto 4, con implementazione, ruolo e motivazione rispetto alla firma dal backend Node via tabella e alla chiave di servizio |
| R3 | Lotto con più classi: opzione (a) `etl.applica_onboarding` oppure (b) più lotti a una classe con l'esito per ultimo |
| R4 | Richieste di aggiornamento e versioni della bozza, compresa la rigenerazione quando il modello si accende |
| R5 | Cosa vede l'EGA in ogni stato, e chi viene avvisato dell'esito (funzionale #33) |
| R6 | Passaggio da Pre-IPO a quotata: partita IVA → ISIN, stesso uuid, `vat_number` nel lotto della quotata |

## Conseguenze

- Il percorso Pre-IPO ha un solo motore, `bynca-etl`, e un solo canale, il database. La web app resta semplice: crea il deal in bozza, scrive la richiesta e legge l'esito.
- Lo schema `etl` cresce con due funzioni per la coda (`prendi_richieste`, `rilascia_richiesta`) e, secondo R3, con una funzione di completamento con più classi.
- Supabase guadagna una Edge Function di firma dei documenti, con un segreto suo.
- Il collettore guadagna un comando `pre-ipo`, cioè la lettura dei documenti caricati: è una versione MINOR (ADR 0009).
- L'esito arriva entro un giro del flusso, non subito.

## Come si torna indietro

- Il flusso `pre-ipo` si spegne togliendo la sua riga in `flussi.tf`. Le richieste restano `in_attesa` nella coda e nessun dato si perde; i deal in bozza restano dell'EGA.
- Si può passare all'opzione B senza toccare la web app: la coda e le funzioni dello schema `etl` restano le stesse, cambia solo chi le chiama.
