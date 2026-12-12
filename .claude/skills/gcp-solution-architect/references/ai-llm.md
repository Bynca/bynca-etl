# AI e modelli linguistici su GCP

## Dove sta il modello

| Opzione | Quando |
|---|---|
| **Gemini API** (chiave, a consumo) | Prototipi e carichi piccoli; tetto di spesa semplice |
| **Vertex AI** (Gemini e modelli del Model Garden) | Produzione su GCP: IAM invece di chiavi, regione dei dati, quote del progetto, batch prediction |
| Modello aperto su Cloud Run con GPU o GKE | Dati che non possono uscire, costo per token alto a volumi molto grandi, modello specializzato |
| Modello di decisione tipizzato (es. Jev / TypeSafe) | Domande piccole a risposta chiusa (sì/no, scelta, punteggio) con probabilità calibrate |

Regola: scegli il modello **più piccolo che passa la valutazione**, non il più grande disponibile.

## Schema di integrazione

```
dominio → porta "decisioni" → adapter (modello vero | regole | memoria)
                     ↳ cache per impronta(modello, versione prompt, input)
                     ↳ tetto di spesa per run + interruttore
                     ↳ log: modello, versione, token, costo, latenza, esito
```

| Elemento | Regola |
|---|---|
| Prompt | File versionato, non stringhe sparse nel codice; la versione entra nella chiave di cache |
| Uscita | Schema strutturato (JSON schema / Pydantic); validazione; un retry con l'errore, poi errore classificato |
| Temperatura | Bassa per estrazione e classificazione; il determinismo si ottiene con cache e versioni, non solo con la temperatura |
| Ritentativi | Solo su errori temporanei (429, 5xx) con backoff; mai su risposta non valida all'infinito |
| Spesa | Stima prima della run, tetto per run, budget con alert sul progetto; il superamento spegne il modello e passa alle regole |
| Dati riservati | Non vanno a un modello senza base contrattuale; minimizzare quello che si manda |

## RAG

| Passo | Scelta predefinita |
|---|---|
| Conversione | PDF → testo con layout (OCR solo se il PDF non ha testo); HTML → testo principale |
| Spezzatura | Per struttura del documento (sezioni, tabelle intere), non solo per lunghezza; sovrapposizione piccola |
| Embedding | Un modello, una versione, registrata su ogni vettore; ricalcolo pianificato quando cambia |
| Archivio | pgvector se c'è già Postgres; Vector Search a scala grande |
| Ricerca | Ibrida: parole chiave + vettori, poi riordino |
| Risposta | Cita la fonte (documento e pagina); senza fonte non si risponde |
| Valutazione | Set di domande con risposta attesa; misura di copertura delle fonti e di fedeltà |

## Costi

| Leva | Effetto |
|---|---|
| Batch per lavori non urgenti | Costo per token più basso, latenza in ore |
| Context caching per contesti lunghi ripetuti | Meno token di input pagati |
| Cache per impronta | Zero costo alla seconda volta |
| Modello piccolo + escalation | Il grande solo quando il piccolo non è sicuro |
| Meno token in ingresso | Mandare solo il pezzo utile, non il documento intero |

## Valutazione e rilascio

1. Set d'oro scritto da una persona, separato da chi sviluppa.
2. Metriche fissate prima della prova (accordo, precisione per classe, costo, latenza p95).
3. Confronto con la versione attuale sullo stesso set, due volte per vedere il rumore.
4. Cambio di modello o prompt = nuova versione registrata, con la possibilità di tornare indietro.
