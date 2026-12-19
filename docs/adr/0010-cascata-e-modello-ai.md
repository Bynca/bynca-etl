# ADR 0010 · Cascata regole → modello decisionale → modello AI, e dove si chiama il modello AI

- **Stato:** accettato il 2026-12-19, approvazione su [#108](https://github.com/Bynca/bynca-etl/pull/108)
- **Data:** 2026-12-19
- **Issue:** [#107](https://github.com/Bynca/bynca-etl/issues/107)
- **Rapporto con gli altri ADR:**
  - scrive la decisione del product owner del 2026-12-17 sulla PR [#59](https://github.com/Bynca/bynca-etl/pull/59) (ADR 0006 «motore semantico»). Quella PR è stata chiusa senza merge, e il numero 0006 è andato al monitoraggio;
  - completa il punto 6 dell'[ADR 0007](0007-collettore-contratto-portabilita.md) (interfaccia di decisione) e ne rispetta il punto 10 (nessun SDK di cloud nel collettore).

## In breve

- I dati si leggono **a cascata**:
  1. le **regole**;
  2. il **modello decisionale** (Jev via TypeSafe), che sceglie fra candidati e non scrive valori nuovi;
  3. il **modello AI** (modello linguistico), solo su quello che manca, con evidenza letterale verificata dal codice.
- Il modello decisionale funziona già. Il **modello AI resta spento** finché la persona non lo accende, con un costo approvato.
- Il modello AI entra nel collettore come **interfaccia**, come l'interfaccia di decisione. L'adattatore che parla con Vertex AI sta in `bynca-etl`. Il collettore resta senza librerie Google.
- Su GCP **si tiene Vertex AI**. Si tolgono solo le due risorse nate per Gemini Decision, che è stato scartato.

## Contesto

- **Spike 031 (12/12/2026):** motore semantico con Gemini Flash su Vertex AI e Jev. Sul benchmark la cascata trova 37 dati giusti su 55; le sole regole ne trovano 33.
- **Product owner, 17/12** (PR #59): vale la cascata, con il modello AI spento finché non c'è l'accesso ai modelli su GCP.
- **Sera del 18/12:** Gemini Decision come secondo fornitore del servizio decisionale (INF-T19) è scartato. Jev resta l'unico fornitore decisionale. La cache delle decisioni va su file in `FILES_DIR` (ADR 0007, punto 5).
- **Nel collettore:**
  - il gancio della cascata (TEC-T13) è pronto ma spento (`decisioni.cascata: spento`);
  - il modello AI sui dati mancanti (INF-T14) è deciso ma non fatto.
- **A valle del collettore:** il modello AI serve anche fuori dal collettore. Lo Company Snapshot (AI con validazione umana) sta nel caricamento o nella piattaforma.
- **Il nodo:** la regola 10 dell'ADR 0007 vieta gli SDK di cloud nel collettore, ma il modello AI è servito da GCP (Vertex AI). Bisogna decidere dove sta la chiamata.
- **Su GCP TEST:** Vertex AI è già attivo. Ci sono l'API `aiplatform.googleapis.com` e il ruolo `roles/aiplatform.user` dell'account di runtime, e la voce «Modelli Gemini» nella dashboard dei costi (`costi.tf`). Ci sono anche il secret `gemini-api-key` e l'account `gemini-decision-test`, nati solo per Gemini Decision (`modelli.tf`).

## Opzioni per la chiamata al modello AI

| | Opzione | Pro | Contro |
|---|---|---|---|
| **A** | **Interfaccia «modello» nel collettore; adattatore Vertex AI in `bynca-etl`**, passato a `esegui()`. In locale: un adattatore finto o le risposte registrate | La cascata sta in un posto solo. Il collettore resta senza cloud (regola 10). Si cambia fornitore senza toccare il dominio, come per le decisioni | Parametro nuovo e facoltativo in `esegui()`: versione MINOR del collettore (ADR 0009). L'adattatore va provato in `bynca-etl` |
| B | **Passo separato in `bynca-etl` dopo la raccolta**: legge il manifest, completa i dati mancanti e scrive file nuovi | Il collettore non cambia | La cascata si spezza in due repo. Il caso dei documenti che si contraddicono (TEC-T13) sta nel collettore e non si può spostare. Dati e prove viaggiano due volte |
| C | **SDK Google nel collettore** come dipendenza facoltativa | Semplice da scrivere | Va contro la regola 10 e contro la portabilità decisa dopo la sospensione del 13/12. Scartata |

**Scelta: A** (la persona, 2026-12-19).

## Decisione

1. **Cascata.** Regole → modello decisionale → modello AI, in quest'ordine.
   - Il modello decisionale **sceglie** (pagine, documenti, una fra le letture trovate).
   - Il modello AI **propone** un valore solo dove le regole non leggono niente, con l'evidenza letterale. Il codice verifica che l'evidenza stia nel documento e applica gli stessi controlli delle regole.
2. **Interfaccia del modello AI** (opzione A).
   - Nel collettore: una porta `modello` accanto a quella delle decisioni, scelta da configurazione (`MODELLO_FORNITORE`, predefinito `spento`).
   - In `bynca-etl`: l'adattatore Vertex AI, con l'account di runtime e senza chiavi.
   - Modello e versione stanno in configurazione, mai nel codice. I test girano senza rete, con le risposte registrate.
3. **Ogni dato porta la sua origine:** regole, modello o caricamento, con il tier e la confidenza. `run.json` dice chi ha deciso e quanto è costato.
4. **Tetto di spesa per run.** Superato il tetto, decidono le regole. Se il fornitore non risponde o sbaglia, la run continua con le regole e l'avviso resta.
5. **Si accende solo con queste quattro cose:**
   - un costo approvato dalla persona;
   - un budget GCP con allarme;
   - il tetto per run;
   - una prova sul set di prova, campo per campo.

   I documenti Pre-IPO riservati **possono** passare dal modello, che resta nel nostro progetto GCP e in Europa (la persona, 2026-12-19).

   Prima si accende il gancio TEC-T13, poi INF-T14, un campo alla volta. Ciascuno deve superare il suo criterio sul set di prova: accordo ≥ 95% su nomi e cariche e nessun valore senza evidenza.
6. **Snapshot in `bynca-etl`.** Il collettore consegna i dati grezzi con la prova e le fonti per blocco. `bynca-etl` costruisce la bozza dello Snapshot in un passo dopo il caricamento, su Vertex AI, con tetto di spesa e log come le altre run. La web app la mostra e gestisce la validazione dell'EGA o del Master. Modello, prompt e audit trail vanno in un ADR dedicato, quando si comincia.
7. **Comunicati.** La cascata entra in tre scelte: quali comunicati leggere a fondo, l'etichetta d'impatto (COM-T09) e se serve l'OCR. Ogni scelta si accende da sola, quando batte le sole regole sul gold di COM-T09 ([bynca-collettore#7](https://github.com/Bynca/bynca-collettore/issues/7)). La qualifica price sensitive resta quella dichiarata alla diffusione.
8. **GCP:**
   - si tengono l'API Vertex AI, il ruolo `aiplatform.user` e la voce dei costi;
   - si tolgono, con una PR Terraform separata, il secret `gemini-api-key` e l'account `gemini-decision-test`. Il piano cancella risorse, quindi l'`apply` lo fa la persona a mano.

## Decisioni della persona (2026-12-19)

| Domanda | Risposta |
|---|---|
| Dove sta la chiamata al modello AI | Opzione A: interfaccia nel collettore, adattatore Vertex AI in `bynca-etl` |
| Documenti Pre-IPO riservati verso il modello | Sì, nel nostro progetto GCP, in Europa |
| Cascata nei comunicati | Sì, in tutte e tre le scelte: lettura a fondo, impatto, OCR |
| Chi costruisce lo Snapshot | `bynca-etl` |

## Conseguenze

- La decisione sulla cascata è scritta. «Gemini tolto» non vuol dire più «niente modelli».
- Il collettore guadagna una seconda interfaccia. Ogni fornitore nuovo è un adattatore, e il dominio non cambia.
- Su GCP resta una dipendenza da Vertex AI, ma solo nell'adattatore di `bynca-etl`. Spostare il collettore altrove vuol dire scrivere un altro adattatore.
- Il costo dei modelli diventa una voce che cresce con le società e con i documenti. Si vede nella dashboard dei costi e in `run.json`.

## Come si torna indietro

- **Modello AI:** `MODELLO_FORNITORE=spento`, e decidono le regole.
- **Opzione A troppo stretta:** si passa a B. L'adattatore resta in `bynca-etl` e cambia solo chi lo chiama.
