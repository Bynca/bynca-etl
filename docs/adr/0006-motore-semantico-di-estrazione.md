# ADR 0006 · Motore semantico di estrazione dei dati dai documenti

Stato: **proposto** · spike 031 conclusa il 12 dic 2026 (esiti qui sotto); decide la persona
Data: 2026-12-11, aggiornato il 2026-12-12
Collegati: ADR 0005 (persistenza e pubblicazione), #41 (flussi per argomento)

## Decisioni già prese (product owner, 11 dic 2026)

| Tema | Decisione |
| --- | --- |
| Modello | **Gemini Flash su Vertex AI** (`gemini-3.8-flash` nella spike), per restare dentro GCP |
| Regione | **UE** (Vertex AI `location: eu`): richieste ed elaborazione in Europa |
| Accesso | **credenziali di default di Google (ADC)**: in sviluppo `gcloud auth application-default login`; su Cloud Run il service account del servizio con il ruolo Vertex AI User. Nessuna chiave in file né in Secret Manager |
| Osservabilità | Cloud Logging, Cloud Trace, Cloud Monitoring; etichette di Vertex AI per il costo per campo; niente Logfire |
| Cache delle risposte | **Firestore**, come lo stato della raccolta (ADR 0005) |
| Spike | tetto 25 $; campi capitale sociale e azioni, poi altri campi dubbi; riferimento il benchmark; criterio di accettazione qui sotto |
| Strategia | **cascata: regole → modello decisionale → modello AI**, sempre seguita dalla verifica del codice (11 dic) |
| Modello decisionale | due connettori, Jev e Gemini Decision, scelti in configurazione; nella spike misurato Jev (12 dic) |

## Esito della spike 031 e strategia finale (12 dic 2026)

**Strategia: una cascata per ogni campo** (decisione del product owner, 11 dic):

1. **Regole del codice.** Se leggono un valore, vale quello: nessun modello chiamato.
2. **Modello decisionale** (filtro): per ogni passo candidato la probabilità che parli davvero del campo; al modello AI
   vanno solo i passi sopra la soglia **del campo**. Connettori: **Jev** (TypeSafe, oggi) e **Gemini Decision**
   (Gemini API; non è su Vertex, quindi fuori dalla regione UE). Si sceglie in configurazione (`MOTORE_FILTRO`).
   Se il filtro non risponde, passa tutto: un suo guasto non fa perdere dati.
3. **Modello AI** (Gemini Flash su Vertex, `eu`, ragionamento minimo): valore e frase citata.
4. **Sempre: verifica e norme del codice** (frase nel testo, numeri nella frase, controlli del campo; per esempio
   «senza categorie le ordinarie sono il totale»).

**Misura sul benchmark** (10 società, 137 documenti, 55 dati): regole 33 giusti (60%), modello da solo 34 (62%),
**cascata 37–38 (67–69%)**, nessun campo peggiorato. Il modello da solo è migliore dove il dato è in prosa (contatti
IR, revisore, azioni con categorie) e peggiore dove le regole hanno una fonte strutturata (sede legale dalla scheda di
Borsa). Sui testi dove le regole non leggono il capitale, il modello ha il 94% di precisione (127 casi controllati);
gli errori rimasti sono capitali di altre società senza nome nella frase. Rumore fra due esecuzioni: 4% delle letture.

**Filtro (Jev):** con soglie per campo evita il 28–34% delle letture del modello AI senza perderne nessuna valida;
sui contatti IR non filtra (soglia 0). Costo del filtro: circa l'1,7% di quello del modello AI.

**Regole come dati:** espressioni, soglie ed elenchi dei controlli in YAML (`config/regole.yaml`), la logica in Python.

**Costi:** 4,01 $ per tutta la spike; circa 0,0025 $ a lettura del modello AI.

## Contesto

L'ETL legge dai documenti delle società (bilanci, semestrali, comunicati, avvisi) dati di stato come il capitale
sociale, il numero delle azioni con le categorie, il consiglio di amministrazione, il revisore. Oggi, nel collettore di
laboratorio, ogni dato si legge con **regole sulle forme di frase già viste** (espressioni regolari) e una regola di
scelta fra documenti.

Le run dell'11 dicembre 2026 hanno mostrato il limite in un solo giorno:

| Caso | Che cosa è successo |
| --- | --- |
| Longino & Cardenal | il capitale era quello di EY nella carta intestata della relazione di revisione; tolto quello, il capitale vero («pari a 1.000.000 euro», valuta dopo l'importo) non si leggeva |
| Varie società | «pari **ad** Euro» non letto |
| Bellini Nautica, Telmes, GT Talent | consiglio scritto in prosa, in elenchi numerati o con «Amm. Delegato»: non letto |
| Green Oleo | ordinarie in una tabella con le azioni a voto plurimo: preso il totale |

Ogni forma nuova è un dato perso o sbagliato; a regime le società saranno circa 250 e i documenti migliaia.

## Decisione proposta

Un **motore semantico di estrazione**, componente atomico della trasformazione, in quattro passi:

1. **Passi (codice)**: individua i 2–4 pezzi del testo dove il dato probabilmente sta, con parole chiave larghe.
2. **Lettura (modello)**: un prompt corto per campo, risposta in formato fisso (Pydantic AI) con **la frase del
   documento copiata come prova**. Il testo va al modello fra delimitatori ed è un dato, non istruzioni.
3. **Verifica (codice)**: la frase citata deve stare nel testo, i numeri nella frase; poi i controlli del campo
   (capitale ≥ 10.000 €, categorie che sommano il totale, almeno due consiglieri…). Una risposta che non passa è
   scartata con il motivo, mai corretta in silenzio.
4. **Nomi (dati)**: dizionari strutturati versionati (cariche → ruoli, nomi precedenti di revisori, EGA e specialist).

La **scelta fra documenti** resta nel codice: vince il documento più recente, la maggioranza solo a parità di data,
la precedenza delle fonti come oggi. Il modello non decide fra documenti.

### Requisiti del componente

- **Atomico**: `estrai(testo, campo) → esito, valore, prova, motivi`. Non conosce run, società, archivi né Supabase.
  Si usa dal task di trasformazione (ADR 0001) come una funzione.
- **Configurabile**: campi, prompt, parole, controlli, modello, prezzi e tetto di spesa in file YAML versionati;
  la versione di un campo invalida solo la sua cache.
- **Monitorabile su GCP**: un evento JSON per lettura sullo standard output (Cloud Logging: `severity`, `message`,
  campo, modello, versione, token, costo, durata, motivi); tracce OpenTelemetry verso Cloud Trace; metriche e avvisi di
  costo in Cloud Monitoring. **Niente Logfire.**
- **Costi sotto controllo**: cache per impronta del passo + campo + versione + modello (Firestore in
  produzione); tetto di spesa per run; a regime solo i documenti nuovi.
- **Tracciabilità**: la frase citata e il documento accompagnano il valore fino al pacchetto della run e alla
  pubblicazione verso Supabase (classe B dell'ADR 0005).

### Come si arriva in produzione

1. **Spike 031** (repository della spike, cartella `motore/`): struttura fatta l'11 dicembre, 10 prove senza rete.
2. Confronto **in parallelo** con le regole del collettore sugli stessi testi, contro il benchmark e i riscontri
   compilati a mano, campo per campo.
3. Il motore sostituisce le regole **campo per campo**, solo dove supera il criterio di accettazione; le regole che
   funzionano restano come strada veloce o di riserva.
4. Poi entra nel collettore e, con la modularizzazione (TEC-T06), nell'ETL come modulo della trasformazione.

### Criterio di accettazione (proposta)

Per ogni campo: accuratezza sul riferimento almeno pari alle regole più 5 punti; nessun dato perso dove le regole erano
giuste; citazioni inventate sotto il 2% delle letture; costo della prima lettura sotto una soglia per società da fissare
con il listino ufficiale del modello scelto.

## Opzioni considerate

| Opzione | Pro | Contro |
| --- | --- | --- |
| A · Solo regole (oggi) | deterministiche, gratuite, veloci | ogni forma nuova è un buco; manutenzione continua; errori plausibili (carta intestata) |
| B · Solo dizionario strutturato | ordina i nomi, si corregge senza codice | non legge una frase in una forma nuova |
| C · Solo modello sul documento intero | legge qualunque forma | costoso, difficile da verificare, può inventare valori plausibili |
| **D · Ibrido: passi dal codice, modello piccolo con prova, verifica nel codice, dizionari** (scelta) | legge forme nuove; ogni valore ha la sua frase; errori del modello fermati dal codice; costo per passo, non per documento | dipendenza da un fornitore di modelli; serve un banco di misura; risposte non perfettamente ripetibili |

## Conseguenze

- Più facile: aggiungere un dato (un blocco YAML e uno schema); spiegare un valore (la frase che lo prova); vedere
  costi ed errori per campo su GCP.
- Più difficile: dipendere da un fornitore di modelli e dal suo listino; mantenere un banco di misura e il riferimento.
- Da decidere dopo la spike: per quali campi il motore sostituisce le regole; la versione del modello in produzione
  (prezzi dal listino ufficiale con la data: per «eu» da confermare).

## Rischi

| Rischio | Mitigazione |
| --- | --- |
| Valori inventati ma plausibili | citazione obbligatoria e controllata, numeri nella citazione, controlli del campo |
| Passo giusto non trovato | parole larghe, più passi, misura dei dati persi rispetto alle regole |
| Costi | modello piccolo, cache per passo, tetto per run, solo documenti nuovi |
| Istruzioni nascoste nei documenti | testo fra delimitatori come dato; uscita solo nello schema |
| Risultati non ripetibili | temperatura bassa, versione del campo nella cache, misura del rumore A/A |

## Fonti

- Vertex AI, prezzi dei modelli generativi (letto l'11 dic 2026): https://cloud.google.com/vertex-ai/generative-ai/pricing
- Vertex AI, Gemini 3.8 Flash (ID e regioni, multi-regione `eu`): https://docs.cloud.google.com/vertex-ai/generative-ai/docs/models/gemini/3-8-flash
- Pydantic AI, Google Cloud (Vertex AI) e credenziali: https://pydantic.dev/docs/ai/models/google-cloud/

- Analisi delle run del collettore dell'11 dicembre 2026 (`docs/piano-di-lavoro.md` del collettore, §5 e §9).
- Scheda della spike: `specs/031-motore-semantico/spec.md` (repository della spike).
- ADR 0001 (task e registro delle run), ADR 0005 (persistenza e pubblicazione verso Supabase).
