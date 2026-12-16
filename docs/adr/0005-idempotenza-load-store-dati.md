# ADR 0005 · Persistenza dell'ETL su GCP, idempotenza e pubblicazione a delta verso Supabase

Stato: **accettato** il 2026-12-11, approvazione su #22
Data: 2026-12-11 (prima stesura 2026-12-10; rivista con le decisioni della persona e le prove su TEST)
Issue: #22 (decisione), #45 (archivio dei file), #46 (database), #41 (flussi schedulati per argomento)
Dipende da: ADR 0001 (lancio, serializzazione, registro delle run)
Aggiornato da: [ADR 0007](0007-collettore-contratto-portabilita.md) per lo stato della raccolta (§6 `raccolta_*` e §7 cache delle decisioni): sta in file nella cartella, non su Firestore

## In breve

- **Google** tiene i file raccolti e il registro di ciò che è già stato inviato.
- **Il Supabase della webapp** riceve i dati finali: solo quelli nuovi o cambiati.
- **Raccolta e caricamento sono due task separati**: se il caricamento fallisce, si ripete solo quello.
- Nessun secondo database e nessun costo fisso su Google.

## Decisioni della persona (2026-12-11)

| Tema | Decisione |
|---|---|
| Destinazione | il Supabase della webapp, che esiste già in bozza e si può ancora modificare |
| Caricamento | separato dalla raccolta: `<flusso>-load`, con la sua coda |
| Storico in Supabase | solo il valore di oggi, salvo vincoli funzionali. Ce ne sono due: **prezzi e volumi**, un anno giorno per giorno (grafico «Andamento»); **dati di bilancio**, un valore per periodo (variazioni) |
| Correzioni a mano | **vince la persona**: l'ETL non tocca più quel campo. Se poi la fonte cambia, avvisa il Master, che decide. I prezzi arrivano sempre dalla fonte |
| Dati che spariscono dalla fonte | **si tengono**, con «non più visto dal»: l'ETL non cancella mai |
| Backup | **una copia al giorno**. Si passa alla copia continua quando ci saranno deal veri |

## Che cosa hanno mostrato le prove

Con dati simulati, su TEST (#53, #57):

- un caricamento fallito si ripete **senza rifare la raccolta**, che costa crediti;
- un caricamento ripetuto **non crea doppioni**; uno in ritardo non copre un dato più nuovo (provato solo in locale);
- due flussi allo stesso orario non si bloccano: i caricamenti si mettono in fila;
- se un caricamento fallisce tre volte, il flusso `recupero` lo rilancia da solo.

Non provato: il delta per impronta, la funzione nel Supabase della webapp e i volumi veri.

## Contesto

### Dove finiscono i dati

Chiarimento della persona (2026-12-11):

- **Supabase è il database della webapp Bynca.** L'app esiste già, insiste su un Supabase già strutturato e da lì
  fornisce tutte le funzioni che stiamo catalogando. Supabase sta fuori da GCP.
- **Il compito finale dell'ETL è alimentare e aggiornare quel Supabase.** La pubblicazione verso Supabase è l'ultimo
  passaggio (la «L»).
- **La persistenza su GCP serve al flusso ETL fino alla trasformazione**: archivio dei file raccolti, dati
  trasformati, stato della raccolta e registro di ciò che è già stato pubblicato. Non serve le letture dell'app.

Ne segue che l'ETL non è il proprietario dei dati che l'app mostra: ne è un **fornitore**. Lo schema di Supabase è di
chi sviluppa l'app; l'ETL scrive solo attraverso un contratto concordato (punto 5).

### Che cosa produce oggi una run (collettore di laboratorio, run da 50 società `2026-12-10T2055Z_3de25a`)

| Gruppo | File | Volume | Natura |
|---|---|---|---|
| Contenuti | PDF e Markdown dei documenti, un file per impronta SHA-256 | archivio cumulativo 2,3 GB (1.283 PDF, 1.124 Markdown, circa 1 MB a PDF) | immutabili |
| Dati trasformati | `societa/<isin>.json` (schema `egm-collettore/2.1`), `facts.jsonl`, `documents.jsonl`, `key_info.csv`, `feed_price_sensitive.json`, `pipeline_ipo.json`, sedute | 16 MB di schede (50 × circa 320 KB), 1.410 fatti, 10.020 documenti trovati | da pubblicare |
| Registri della run | `manifest.jsonl` (richieste), `decisioni.jsonl` (servizio decisionale), `run.json`, `qualita.json` | 2 MB + **22 MB** + 60 KB | audit e analisi |
| Stato fra run | registro dei documenti, memoria dei siti IR, PDF illeggibili, cache delle decisioni (23.898 voci), copie delle pagine del giorno | 1 MB + 12 KB + 24 KB + 94 MB + 8 MB | stato operativo |

Il contratto dei dati del collettore (`docs/contratto-dati.md`, TEC-T05) dà già: la **chiave stabile della società**
(ISIN, poi partita IVA, poi nome normalizzato), la **data del valore** su ogni fatto, il **perimetro della run** (fonti
tentate) e lo **stato di ogni campo** (`trovato`, `cercato_non_trovato`, `non_cercato`).

### I tipi di run (`docs/frequenze-aggiornamento.md` del collettore, #41)

| Flusso | Frequenza | Argomenti | Tutto o delta |
|---|---|---|---|
| `prezzi` | ogni 15 minuti in orario di mercato; sedute 1 volta al giorno | quotazione corrente, sedute | quotazione: tutto (istantanea); sedute: delta |
| `comunicati` | ogni 15 minuti, 7–20 | comunicati nuovi, prezzo al momento, canale price sensitive, PDF nuovi | delta |
| `giornaliero` | 1 volta al giorno | lista società, profilo, notizie, siti IR dovuti, documenti IR, pipeline IPO, qualità | lista e profilo: tutto; notizie e documenti: delta |
| `mensile` | 1 volta al mese | registro EGA, settore | tutto |
| `completo` | rilascio, ricostruzione, società nuova | tutto | tutto |

### Vincoli

- Uno storage e un database su GCP, una cache solo se serve; regione unica `europe-west1` (ADR 0001).
- Costo il più vicino possibile a zero quando il sistema è fermo; ogni costo fisso chiede il via esplicito.
- Test e avvio in locale senza GCP né Supabase di produzione.
- Regola di prodotto: l'archivio tiene tutto; nel Post-IPO il dato è automatico, nel Pre-IPO il sistema propone e
  l'EGA decide (decisione del 2026-12-04).
- Dati di mercato con licenza (EMDA): registro di chi vede cosa per 5 anni (FO-30), che sta dal lato dell'app.

## Decisione

### 1. Quattro livelli, quattro posti

```mermaid
flowchart LR
    subgraph RUN["Due task su Cloud Run (ADR 0001)"]
        R["flusso: raccolta e trasformazione"]
        P["flusso-load: pubblicazione"]
    end
    subgraph GCS["Cloud Storage · europe-west1"]
        B1[contenuti/pdf, contenuti/md<br/>per impronta, immutabili]
        B2[run/.../pacchetto<br/>output trasformato + registri]
        B3[pubblicazioni/.../lotto<br/>ciò che è stato inviato]
    end
    subgraph FS["Firestore"]
        F0[runs/run_key<br/>ADR 0001]
        F1[raccolta/*<br/>registro documenti, siti IR, cache decisioni]
        F2[pubblicato/*<br/>impronta pubblicata per record]
        F3[lotti/*<br/>esito di ogni invio]
    end
    subgraph SB["Supabase della webapp (fuori da GCP)"]
        S1[schema etl: lotti in arrivo<br/>e funzioni di applicazione]
        S2[(tabelle dell'app)]
    end
    BQ[BigQuery: tabelle esterne<br/>solo analisi]
    R --> B1
    R --> B2
    R -.->|lancia| P
    R <--> F1
    R --- F0
    B2 --> P
    P <--> F2
    P --> B3
    P --> F3
    P -->|lotto idempotente| S1
    S1 --> S2
    B2 -.-> BQ
```

| Livello | Posto | Che cosa | Perché lì |
|---|---|---|---|
| **Bronzo** | Cloud Storage | contenuti per impronta; il pacchetto di ogni run (output trasformato + registri) | immutabile ed economico; da qui si ripubblica tutto senza rifare la raccolta (#45) |
| **Argento** | Cloud Storage | i **lotti di pubblicazione**: i record nel formato concordato con Supabase, esattamente come inviati | audit di ciò che è arrivato all'app; si possono rinviare uguali |
| **Stato** | Firestore | stato della raccolta, registro di ciò che è pubblicato (impronta per record), esito dei lotti; il registro delle run resta come nell'ADR 0001 | letture e scritture per chiave, nessun costo fisso, già in uso |
| **Oro** | Supabase (dell'app) | i dati che l'app mostra, nel suo schema | l'app ne è proprietaria |
| Analisi | BigQuery, tabelle esterne sui JSONL in Cloud Storage | registri delle run, storico dei pacchetti | zero dati propri, zero costo fisso |

**Nessun Cloud SQL.** La prima stesura di questo ADR lo proponeva come database dei dati di business; con Supabase
come destinazione non serve un secondo Postgres su GCP. I dati trasformati stanno nei pacchetti, la storia di ogni
osservazione si interroga da BigQuery, e ciò che serve per decidere il delta sono letture per chiave (Firestore).
Si rivaluta solo se la trasformazione richiede query relazionali fra molte società (punto «Da rivedere»).

### 2. Il pacchetto della run (bronzo)

La struttura delle cartelle è **indicativa**: si fissa quando si collega il crawler vero. Il bucket c'è già (#45). Valgono da
subito tre regole: il file che chiude il pacchetto si scrive per ultimo, nulla si sovrascrive, gli originali si tengono
**5 anni** (vademecum funzionale).

```text
gs://<project>-files/
  contenuti/pdf/<sha256[0:2]>/<sha256>.pdf        scritto solo se assente (ifGenerationMatch=0)
  contenuti/md/<sha256[0:2]>/<sha256>.md
  run/<flusso>/<aaaa>/<mm>/<gg>/<run_key>/<correlation_id>/
      dati/societa/<chiave>.json, dati/facts.jsonl, dati/documents.jsonl, dati/sedute.jsonl, ...
      registri/manifest.jsonl, registri/decisioni.jsonl, registri/run.json, registri/qualita.json
      pacchetto.json                               scritto per ultimo: il pacchetto è completo
  pubblicazioni/<flusso>/<aaaa>/<mm>/<gg>/<lotto_id>.jsonl
  cache/pagine_del_giorno/...                      ciclo di vita: cancellate dopo 8 giorni
```

`pacchetto.json`: `run_key`, `correlation_id`, `flusso`, `schema`, versione del collettore, `perimetro`, elenco dei file
con impronta e righe, e `pacchetto_sha` (impronta dell'elenco ordinato). Senza `pacchetto.json` il pacchetto non esiste
per la pubblicazione. Se `pacchetto.json` c'è già, la raccolta **non si rifà**, nemmeno con `force`: costa crediti. Se manca,
un nuovo tentativo scrive in una cartella nuova. Oggi la prova usa `dati.json` al posto di `pacchetto.json`.

### 3. Classi di informazione

La classe decide la chiave, la regola di scrittura, lo storico e **chi è il proprietario in Supabase**.

| Classe | Esempi | Chiave naturale | Regola | Storico | Proprietario in Supabase |
|---|---|---|---|---|---|
| A · Entità con stato | società, identificativi, profilo, EGA, specialist, revisore, settore, organi sociali | chiave stabile del contratto | sostituisce se l'impronta cambia | versioni nei pacchetti; in Supabase solo il valore di oggi | ETL per le Post-IPO; sui campi corretti a mano vince la persona (punto 5) |
| B · Fatti estratti | capitale sociale, azioni, flottante, data di ammissione, ricavi, PFN | (società, campo, periodo, fonte, documento) | nuova versione solo se il valore cambia | nei pacchetti con data del valore e di osservazione; in Supabase un valore per periodo | ETL |
| C · Eventi immutabili | comunicati, documenti (metadati e link), notizie, internal dealing, prezzo al momento del comunicato | id della fonte o impronta | inserisci se assente; mai modificare | non serve | ETL |
| D · Eventi con stato | eventi a calendario (confermata, da confermare, rinviata) | (società, tipo, data originaria) o id della fonte | sostituisce | versioni nei pacchetti | ETL |
| E · Serie | sedute; quotazione corrente | (ISIN, seduta); (ISIN) | sedute: upsert per giorno; quotazione: sostituisce | la serie, un anno in Supabase | ETL |
| F · Proposte Pre-IPO | campi del deal ricavati dai documenti, stato del deal dai fatti pubblici | (deal, campo) | solo proposta, mai sul campo dell'EGA | nei pacchetti | **app (EGA)**: l'ETL scrive solo in una tabella di proposte |
| G · Stato della raccolta | registro dei documenti, siti IR, illeggibili, cache delle decisioni | URL normalizzato, dominio, contesto | upsert | no | non va in Supabase |
| H · Registri | richieste, decisioni, qualità | — | solo nel pacchetto | il pacchetto | non va in Supabase (una sintesi per run, se l'app la vuole) |

| Flusso | Classi che può pubblicare |
|---|---|
| `prezzi` | E |
| `comunicati` | C, B (fatti letti dai comunicati) |
| `giornaliero` | A, B, C, D, F |
| `mensile` | A (EGA, settore) |
| `completo` | tutte |

### 4. Idempotenza, su tre livelli

| Livello | Chiave | Proprietario | Comportamento |
|---|---|---|---|
| Lancio | `run_key` = flusso + slot | piattaforma (ADR 0001) | una run per slot; lucchetto su Firestore |
| Pacchetto | `pacchetto_sha` | ETL | un pacchetto completo si pubblica una volta; con `force` di nuovo (vedi sotto) |
| Record | chiave naturale + **impronta del record** | ETL e funzione di Supabase | si invia solo se l'impronta è diversa da quella già pubblicata; Supabase la riapplica senza effetti se arriva due volte |

**Delta.** Per ogni record del pacchetto la pubblicazione calcola l'impronta (SHA-256 del record nel formato
concordato) e la confronta con `pubblicato/{classe}/{chiave}` in Firestore. Nel lotto vanno solo i record nuovi o
cambiati. Dopo la conferma di Supabase si aggiorna `pubblicato` con impronta, `osservato_il` e `lotto_id`. Un pacchetto
«completo» e uno «a delta» passano dallo stesso codice: il delta lo fa il confronto delle impronte.

**Lotto.** `lotto_id` = SHA-256 di (`pacchetto_sha`, classe, elenco ordinato delle impronte dei record). Lo stesso
lotto ha sempre lo stesso id. Supabase registra i lotti applicati (`etl.lotto`, chiave `lotto_id`): un lotto che
arriva due volte (ritentativo dopo un timeout, conferma persa) si scarta senza toccare nulla.

**Regole per record, applicate dalla funzione in Supabase** (punto 5):

1. upsert per chiave naturale solo se l'impronta cambia (`… WHERE impronta IS DISTINCT FROM excluded.impronta`);
2. **monotonia**: si sostituisce solo con un'osservazione più recente (`excluded.osservato_il >= corrente.osservato_il`).
   Un pacchetto vecchio ripubblicato non riporta indietro lo stato;
3. **assenza ≠ cancellazione**: un dato che una run non trova non si cancella; se la fonte era nel perimetro tentato
   (`cercato_non_trovato`) si aggiorna solo «non più visto dal»;
4. **vince la persona**: un campo corretto a mano nell'app (Master) o deciso dall'EGA non si sovrascrive. Se la fonte porta
   un valore diverso da quello che aveva al momento della correzione, si segnala al Master.

**`force`.** Su `<flusso>-load` ripete solo la pubblicazione: se i record sono uguali, il confronto delle impronte non invia
nulla. Su `<flusso>` non rifà una raccolta già completa; per rifarla si cancella prima il suo pacchetto. Per riparare
Supabase (dati cancellati o alterati dal lato app) c'è la modalità **ripubblica**: ignora `pubblicato` e rinvia tutti i
record di un pacchetto; le regole 1–4 la rendono sicura.

**Ordine.** I lotti di una stessa società e classe si applicano in ordine di `osservato_il`; nella fase 2 il lucchetto
per società previsto nell'ADR 0001 vale anche per la pubblicazione.

**Coerenza fra Firestore e Supabase.** Firestore si aggiorna solo dopo la conferma di Supabase. Se la conferma si
perde, al ritentativo il lotto ha lo stesso `lotto_id` e Supabase lo scarta: nessun doppione, al più un invio in più.

### 5. Il contratto con Supabase

Lo schema dell'app è di chi sviluppa l'app; l'ETL non scrive direttamente nelle sue tabelle.

- In Supabase si crea uno schema **`etl`**, concordato con l'app: tabelle di arrivo per classe e una funzione
  `etl.applica_lotto(lotto jsonb)` (`security definer`, scritta e mantenuta con l'app) che applica le regole 1–4 dentro
  una transazione e registra il lotto in `etl.lotto`.
- L'ETL usa un **ruolo Postgres dedicato** (`etl_scrittore`) con il solo permesso di eseguire le funzioni di `etl`:
  niente accesso diretto alle tabelle dell'app, niente chiave `service_role`.
- Connessione dal task Cloud Run al pooler di Supabase (Supavisor) in TLS, in modalità transazione; credenziali in
  Secret Manager.
- I file (PDF, Markdown) restano in Cloud Storage. Nell'app vanno metadati e link alla fonte originale; se l'app vorrà
  servire una copia (per esempio un PDF che la fonte non tiene più) si decide con l'app e con i termini d'uso delle fonti.
- Versione del contratto (`etl.versione_contratto`): una modifica che non è un'aggiunta cambia la versione e si
  rilascia insieme dai due lati, come per il contratto del collettore.

- La funzione `security definer` sta in uno schema non esposto dalle API, con `search_path` fisso e il permesso di
  eseguirla tolto a tutti tranne `etl_scrittore`.

**Che cosa serve nella webapp** per ricevere i dati. Lo schema è una bozza, quindi è il momento giusto:

1. un posto per la quotazione ogni 15 minuti, con l'ora dell'aggiornamento;
2. i dati di bilancio come numeri, per società, voce e periodo;
3. il link all'originale su comunicati e documenti;
4. il codice della fonte, o l'impronta, su comunicati e documenti: è ciò che evita i doppioni;
5. per ogni dato, da dove viene, quando è stato visto l'ultima volta e se l'ha corretto una persona.

**Da concordare con chi sviluppa l'app**: la corrispondenza dei campi con il contratto `egm-collettore/2.1`, quali campi si
possono correggere e se Supabase limita gli indirizzi di provenienza.

### 6. Stato su Firestore

| Collezione | Documento | Contenuto | Volume |
|---|---|---|---|
| `runs` | `run_key` | lucchetto e stato della run (ADR 0001) | esistente |
| `raccolta_documenti` | URL normalizzato | impronta, Markdown presente, rifiuti, illeggibile, verificato il | circa 1.500 oggi, decine di migliaia a regime |
| `raccolta_siti_ir` | dominio | motore, pagina IR, deciso il | una per società |
| `raccolta_decisioni` | impronta del contesto | esito del servizio decisionale, versione delle regole | circa 24.000 oggi |
| `pubblicato` | classe + chiave naturale | impronta pubblicata, `osservato_il`, `lotto_id` | decine di migliaia |
| `lotti` | `lotto_id` | flusso, run, record inviati, esito, durata | uno per invio |

Le voci che oggi sono file JSON del collettore diventano documenti Firestore; per la produzione si parte da uno stato
pulito: dal laboratorio si porta solo ciò che fa risparmiare (impronte e Markdown già convertiti), non rifiuti e
illeggibili presi da un'altra rete.

### 7. Cache: nessuna risorsa dedicata

| Bisogno | Soluzione |
|---|---|
| Pagine già lette nel giorno | `cache/pagine_del_giorno/` in Cloud Storage con ciclo di vita a 8 giorni |
| Pagine già lette nella run | memoria del processo (collettore v0.9.91) |
| Decisioni del servizio | `raccolta_decisioni` su Firestore |
| Letture dell'app | fuori da questo ADR: sono di Supabase e dell'app |

Memorystore (26,94–41,61 $ al mese fissi più la VPC, ADR 0001) non serve.

### 8. Storico, backup e ripristino

- **Storico**: in Supabase solo quello deciso sopra. Tutti i valori vecchi restano nei pacchetti, interrogabili con
  BigQuery (tabelle esterne).
- **Cloud Storage**: versioning degli oggetti, già attivo. Nessuna cancellazione automatica degli originali.
- **Firestore**: backup giornaliero programmato, conservato 7 giorni; il ripristino va in un database nuovo dello stesso
  progetto. Il ripristino al minuto (PITR) per ora non serve: lo stato si ricostruisce, e perderlo costa crediti e tempo,
  non dati.
- **Supabase**: una copia al giorno, a cura dell'app. È la copia più importante: deal, utenti e correzioni **non si
  ricostruiscono**. Va verificato che il piano in uso la comprenda.

| Cosa si perde | Quanto si perde al massimo | Come si torna indietro |
|---|---|---|
| Dati dell'ETL in Supabase | niente: si ripubblicano dai pacchetti | ore, da misurare su TEST |
| Dati scritti dalle persone in Supabase | un giorno | ripristino della copia |
| Stato su Firestore | un giorno | ripristino della copia |
| Pacchetti e lotti | niente per quelli completi | versione precedente del file |

### 9. Schema dei componenti

![Schema dei componenti: fonti esterne, servizio ETL su Cloud Run con raccolta, trasformazione e pubblicazione, Cloud Storage, Firestore, servizi di supporto, Supabase della webapp](0005-componenti.svg)

Le porte sono in `src/etl/ports.py`: `RunLedgerPort` (facade dei task), `ArchivioPort` (Cloud Storage), `StatoPort`
(Firestore) e `PubblicazionePort` (Supabase). Ogni porta ha un adapter per GCP o Supabase e uno in memoria per i test.
I servizi di supporto sono Secret Manager (chiavi di Crawl4AI, LLM e Supabase), BigQuery (tabelle esterne sui
pacchetti) e Cloud Logging.

| Componente | Responsabilità | Se si ferma |
|---|---|---|
| Cloud Scheduler e Cloud Tasks | lanciano un flusso per slot e ritentano | la run dello slot non parte; il successivo recupera il delta |
| Facade dei task | serializza le run (ADR 0001), assegna `run_key` e `correlation_id` | — |
| Raccolta | legge le fonti attraverso Crawl4AI, scarica i documenti, chiede le decisioni | run fallita, ritentata; nessuna pubblicazione parziale |
| Trasformazione | produce il pacchetto nel contratto del collettore | come sopra |
| Pubblicazione | confronta le impronte, compone i lotti, li invia, aggiorna `pubblicato` | i pacchetti restano da pubblicare; il ritentativo rimanda lo stesso lotto |
| Cloud Storage | bronzo e argento, immutabili | nessuna run può chiudersi; nessun dato perso |
| Firestore | stato e registri | vedi «Rischi» |
| Schema `etl` in Supabase | applica i lotti con le regole 1–4 | lotti in attesa; l'app mostra l'ultimo stato pubblicato |

## Opzioni considerate

### Dove tenere i dati trasformati e lo stato su GCP

| Opzione | Costo (fase 1 / fase 2) | Pro | Contro |
|---|---|---|---|
| **A · Cloud Storage + Firestore** (scelta) | circa 0 $ / pochi $ al mese, nessun costo fisso | già in uso (Firestore); letture per chiave; storico nei file; si interroga con BigQuery | niente join; le query trasversali passano da BigQuery |
| B · Cloud Storage + Cloud SQL PostgreSQL | circa 10 $ / 30–55 $ al mese fissi | vincoli unici, transazioni, SQL | secondo Postgres oltre a Supabase; costo fisso; i dati che contano stanno comunque in Supabase |
| C · Cloud Storage + BigQuery come stato | circa 0 $ | ottimo per analisi | letture per chiave lente e DML con quote: non adatto al confronto record per record ogni 15 minuti |
| D · Tutto in Supabase (stato e arrivi nello schema `etl`) | 0 $ su GCP | un solo database | l'ETL dipende dall'app anche per decidere il delta; carico e rischi sul database dell'app; lo stato della raccolta non è un dato dell'app |

### Come scrivere in Supabase

| Opzione | Esito |
|---|---|
| Scrittura diretta nelle tabelle dell'app con `service_role` | scartata: chiave che salta tutte le regole di sicurezza, due scrittori sulle stesse tabelle |
| API REST (PostgREST) di una funzione `rpc` | possibile; richiede una chiave o un JWT con ruolo dedicato. Va bene se l'app preferisce non aprire il pooler |
| **Connessione Postgres con ruolo dedicato che esegue solo `etl.applica_lotto`** (scelta) | transazione per lotto, nessun accesso alle tabelle, regole di proprietà dei campi dentro il database dell'app |

### Coda fra raccolta e pubblicazione (#22, opzione 3)

Una coda serve, ed è già in funzione: la raccolta salva i file e lancia `<flusso>-load` sulla coda `etl-load`, che esegue un
caricamento alla volta. Scartata la pubblicazione dentro lo stesso task: un errore del database farebbe ripartire tutto.

## Costi stimati

Prezzi in USD dai listini ufficiali consultati il 2026-12-10 (copie con data 2026-10-27).

| Voce | Fase 1 (96 run al giorno) | Fase 2 (250 società; prezzi e comunicati ogni 15 minuti) |
|---|---|---|
| Cloud Storage (Standard `europe-west1`, 0,020 $/GB/mese) | pochi GB: circa 0,1 $ | circa 10 GB di contenuti iniziali + crescita: 0,2–1 $; operazioni di classe A 0,005 $ ogni 1.000: < 1 $ |
| Firestore (gratuiti al giorno: 50.000 letture, 20.000 scritture; poi 0,03 $ ogni 100.000 letture, 0,09 $ ogni 100.000 scritture) | 0 $ | pochi $: la run giornaliera legge l'impronta di ogni record (decine di migliaia di letture), i flussi a 15 minuti solo i record nuovi |
| BigQuery (1 TiB di query e 10 GiB di storage gratuiti al mese) | 0 $ | 0 $ |
| Uscita di rete verso Supabase (traffico Internet, circa 0,12 $/GB) | centesimi | centesimi: lotti di pochi MB al giorno |
| **Totale** | **circa 0 $, nessun costo fisso** | **pochi $ al mese, nessun costo fisso** |

Se Supabase chiederà un indirizzo IP fisso di provenienza, serve Cloud NAT con IP statico: costo da verificare prima
del via.

## Conseguenze

### Sul codice

- `StorePort` (`create_job`, `update_job_status`, `upsert_records`, `count_records`) si ritira: lo stato del job sta nel
  registro delle run (ADR 0001) e i dati non stanno più in un database dell'ETL. Al suo posto:
  - `ArchivioPort`: `metti_contenuto`, `scrivi_pacchetto`, `leggi_pacchetto`, `scrivi_lotto`. Adapter: Cloud Storage;
    in locale e nei test, filesystem e memoria.
  - `StatoPort`: stato della raccolta, `pubblicato`, `lotti`. Adapter: Firestore; in locale, memoria o emulatore.
  - `PubblicazionePort`: `applica_lotto(lotto) -> EsitoLotto`. Adapter: Supabase (ruolo `etl_scrittore`); in locale,
    Supabase CLI o un Postgres con lo schema `etl` e una copia delle tabelle dell'app; nei test, memoria.
- La facade dei task ha già `<flusso>` e `<flusso>-load` (#57): la pubblicazione prende il posto del caricamento di prova.
- `DatabasePort`, usata nelle prove, diventa `PubblicazionePort`.
- Il collettore scrive già il pacchetto quasi in questo formato: mancano `pacchetto.json` e i percorsi per impronta.

### Sull'infrastruttura

- #45 resta com'è: il bucket privato con versioning è già attivo.
- #46 cambia: niente Cloud SQL. Diventa «pubblicazione verso il Supabase della webapp, backup giornaliero e prova di
  ripristino».
- Secret Manager per le credenziali di Supabase (#13).
- In Supabase (con l'app): schema `etl`, funzione `applica_lotto`, ruolo `etl_scrittore`, migrazioni versionate.

### Che cosa diventa più facile

- Nessun costo fisso su GCP per i dati.
- Ripubblicare o ricostruire i dati dell'app senza rifare la raccolta.
- Spiegare da dove viene un dato: record in Supabase → `lotto_id` → pacchetto → documento per impronta → richiesta.

### Che cosa diventa più difficile

- Il contratto con l'app è una dipendenza fra due squadre: ogni cambio di schema va concordato.
- Le regole di proprietà dei campi vivono nella funzione di Supabase, fuori dal repository dell'ETL: servono test
  di contratto da entrambi i lati.

### Da rivedere

- Se la trasformazione dovrà confrontare molte società insieme (per esempio peer e mediane), valutare BigQuery o un
  database relazionale per l'argento.
- Fase 2: lucchetto per società anche sulla pubblicazione (ADR 0001).

## Rischi

| Rischio | Mitigazione |
|---|---|
| Lo schema di Supabase non corrisponde al contratto del collettore | mappa dei campi concordata prima di #46; test di contratto con lo schema `etl` |
| L'ETL sovrascrive una correzione fatta nell'app | regola 4 nella funzione `applica_lotto`; elenco dei campi correggibili concordato con l'app |
| Il piano di Supabase non comprende le copie | verificarlo prima dei primi dati veri |
| Firestore non raggiungibile | la run fallisce e Cloud Tasks la ritenta; pacchetti su Cloud Storage; nulla di pubblicato si perde perché `pubblicato` si aggiorna solo dopo la conferma di Supabase; l'app continua a leggere da Supabase |
| L'emulatore di Firestore scambiato per persistente | in locale l'emulatore non salva nulla per default: solo test |
| Supabase non raggiungibile | il lotto resta da inviare (stato in `lotti`); Cloud Tasks ritenta; i pacchetti non si perdono |
| Firestore e Supabase disallineati | `lotto_id` deterministico ed `etl.lotto` in Supabase; modalità «ripubblica» per riallineare |
| Crescita dei registri (`decisioni.jsonl` 22 MB a run) | solo in Cloud Storage, con ciclo di vita |
| Limite di connessioni del piano Supabase | pooler in modalità transazione; un lotto per transazione, non una connessione per record |

## Fonti

Consultate il 2026-12-10.

- Cloud Storage, prezzi: https://cloud.google.com/storage/pricing e https://cloud.google.com/storage/docs/pricing
- Firestore, prezzi: https://cloud.google.com/firestore/pricing
- BigQuery, prezzi: https://cloud.google.com/bigquery/pricing
- Cloud SQL, prezzi (per l'opzione B): https://cloud.google.com/sql/pricing
- Firestore, replica, PITR e backup programmati (consultato il 2026-12-11):
  https://cloud.google.com/firestore/docs/disaster-recovery
- Memorystore: prezzi citati nell'ADR 0001
- Contratto dei dati del collettore: `docs/contratto-dati.md` (egm-platform) e
  `backend/specifiche/contratto-dati-collettore.md` (vademecum tecnico)
- Frequenze di aggiornamento: `docs/frequenze-aggiornamento.md` (egm-platform)

Non verificati:

- lo schema del Supabase dell'app: visto l'11 dicembre 2026 come bozza, da rivedere; la mappa dei campi non è ancora fatta;
- se il piano Supabase in uso comprende le copie giornaliere;
- il prezzo per GB del traffico in uscita da `europe-west1` verso Internet (il valore citato viene da un esempio del
  listino di Cloud Storage);
- il costo di Cloud NAT con IP statico, se servirà;
- i limiti di connessione del piano Supabase in uso.
