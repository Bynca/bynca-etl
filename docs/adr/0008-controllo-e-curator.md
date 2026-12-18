# ADR 0008 · Dashboard di controllo e agente curator, in locale e slegati dal cloud

- **Stato:** accettato il 2026-12-18, approvazione su [#91](https://github.com/Bynca/bynca-etl/pull/91) (proposto il 2026-12-15)
- **Data:** 2026-12-15
- **Issue:** [#90](https://github.com/Bynca/bynca-etl/issues/90)
- **Rapporto con gli altri ADR:** usa la copia del monitoraggio dell'[ADR 0006](0006-monitoraggio-su-supabase.md) come unica fonte; realizza in locale l'«app di monitoraggio» che l'ADR 0006 prevedeva. Lascia valido l'[ADR 0004](0004-osservabilita-monitoraggio.md): log, alert email e dashboard del cloud restano per il troubleshooting. Segue l'[ADR 0007](0007-collettore-contratto-portabilita.md) per il collettore.

## In breve

- Un repo privato nuovo, **`Bynca/bynca-controllo`**, con due pezzi: una **dashboard** e un **agente curator**.
- Legge **solo dal Supabase di monitoraggio** (Postgres): nessuna API del cloud, quindi funziona uguale qualunque sia il cloud sotto.
- **Si lancia in locale** e si apre dal browser su `127.0.0.1`. Non va sulla piattaforma di backend e non è pubblicato su internet.
- Il curator **non corregge niente**: raggruppa gli errori e apre **PR in bozza** con la bozza di un **ADR di ottimizzazione** sul repo dove sta la causa. Decide sempre la persona.

## Contesto

- Lo stato delle run oggi si vede dalle dashboard di GCP (ADR 0004). Il 13/12/2026 l'account GCP è stato bloccato: per giorni non si è visto niente. Una dashboard legata al cloud non sopravvive a un cambio di cloud né a un blocco.
- L'ADR 0006 copia già ogni 10 minuti eventi, run, flussi, costi, stabilità e incidenti in un Supabase dedicato, schema `monitoraggio`, con viste pronte (`stato_flussi`, `ultime_24_ore`, `problemi`, `costi_30_giorni`, `aggiornamento`). È la fonte giusta: è Postgres, sta fuori dal cloud e non tocca le run.
- Con l'ADR 0007 il lavoro si divide in comandi del collettore da al massimo 10 minuti: servono un posto per vedere durate ed errori di ogni comando e un modo ordinato per trasformare gli errori ricorrenti in decisioni.
- Le decisioni del progetto vivono negli ADR e il lavoro nelle issue e nelle PR di GitHub.

### Decisioni della persona (2026-12-15)

| Tema | Decisione |
|---|---|
| Dove sta | repo nuovo nell'organizzazione Bynca |
| Compiti | dashboard di controllo di tutti i task e job; agente curator che censisce gli errori in PR su `bynca-etl` o `bynca-collettore`, per nuovi ADR di ottimizzazione |
| Dove gira | non sulla piattaforma di backend: in locale, durante i test, aperto dal browser |

## Opzioni

### Dashboard

| Opzione | Come | Pro | Contro | Esito |
|---|---|---|---|---|
| **A. Streamlit** | app Python che legge le viste con `psycopg` | stesso linguaggio di tutto il resto; mostra anche le proposte del curator e lo lancia con un pulsante; un comando per avviarla | grafica meno ricca di Grafana | **scelta** |
| B. Grafana in Docker | sorgente dati Postgres, dashboard in JSON nel repo | grafici e soglie pronti, zero codice | il curator resta un programma a parte; serve Docker; un secondo strumento da imparare | di riserva, se servono grafici più ricchi |
| C. Web app (Next.js) | frontend come la webapp | la si potrebbe poi pubblicare | molto più codice per lo stesso risultato | scartata per ora |

### Curator

| Opzione | Come | Pro | Contro | Esito |
|---|---|---|---|---|
| **A. Claude Code senza interfaccia** | uno script prepara il fascicolo degli errori; Claude Code (`claude -p`) lo studia sul clone del repo e apre la PR con `gh` | nessun codice di agente da scrivere: lettura del codice, git e `gh` ci sono già; gira dove gira la dashboard | serve Claude Code installato in locale | **scelta** |
| B. Claude Agent SDK | un programma Python con l'agente e i suoi strumenti | gira anche senza Claude Code, per esempio in un job | più codice da scrivere e mantenere | di riserva: se il curator dovrà girare da solo a orario |
| C. Regole senza modello | solo raggruppamento e PR con i numeri | nessun costo di modello | non propone niente: diventa un elenco | assorbita in A come primo passo deterministico |

## Decisione

### 1. Architettura

```mermaid
flowchart LR
  subgraph Cloud["Cloud (oggi GCP)"]
    R[run, task, comandi] --> C[copia del monitoraggio<br/>ADR 0006, ogni 10 minuti]
  end
  C --> M[(Supabase monitoraggio<br/>schema monitoraggio)]
  subgraph Locale["Mac della persona: bynca-controllo"]
    D[Dashboard<br/>Streamlit, 127.0.0.1] -- legge le viste --> M
    K[Curator] -- legge problemi ed eventi --> M
    D -- pulsante --> K
  end
  K -- PR in bozza + bozza ADR --> E[Bynca/bynca-etl]
  K -- PR in bozza + bozza ADR --> L[Bynca/bynca-collettore]
```

### 2. Dashboard

| Pagina | Fonte | Contenuto |
|---|---|---|
| Stato | `stato_flussi`, `aggiornamento` | ogni flusso: ultima run, esito, prossimo orario; «dati aggiornati alle hh:mm» |
| Run e comandi | `run`, `eventi` | elenco filtrabile per flusso, comando, esito, giorno; durata contro il limite dei 10 minuti |
| Problemi | `problemi`, `incidenti` | fallimenti, ritentativi, run mancanti, alert aperti |
| Costi | `costi_30_giorni` | euro stimati per voce e per giorno |
| Curator | GitHub (PR con etichetta `curator`) | casi aperti, PR proposte, loro stato |

Le ore si mostrano in ora italiana; nel database restano in UTC.

### 3. Curator

1. **Legge** da `monitoraggio` i problemi dall'ultima volta: fallimenti, ritentativi, run mancanti, comandi oltre i 10 minuti, costi fuori dal solito.
2. **Raggruppa** con una regola fissa, senza modello: impronta = repo d'origine + flusso o comando + `error_type` + evento. Ogni impronta è un **caso**, con i conteggi, la finestra di tempo e alcuni `run_key` di esempio.
3. **Non ripete**: il registro dei casi è GitHub stesso. Prima di aprire una PR il curator cerca l'impronta fra le PR e le issue con l'etichetta `curator`; se il caso è già aperto, aggiunge un commento con i numeri nuovi.
4. **Studia** i casi nuovi oltre una soglia (per esempio 3 volte in 7 giorni): Claude Code legge il codice del repo d'origine e scrive la bozza di un ADR di ottimizzazione (contesto con i numeri, opzioni, proposta, rischi, come si torna indietro).
5. **Propone**: apre una **PR in bozza**, etichetta `curator`, con il solo file dell'ADR (stato *proposto dal curator*) e l'impronta nel testo. Nessuna modifica al codice.

| Regola | Perché |
|---|---|
| Solo PR in bozza, mai unire, mai toccare `main` | decide la persona; le PR seguono le regole di ogni repo |
| ADR nel repo dove sta la causa | `bynca-etl`: lancio, code, caricamento, infrastruttura; `bynca-collettore`: comandi e raccolta (lì nasce `docs/adr/`). Una scelta che tocca tutti e due va in `bynca-etl` |
| Al massimo N PR per giro (predefinito 3) e un tetto di spesa per giro | niente valanghe di PR, costo sotto controllo |
| Il curator si lancia a mano, dalla dashboard o dalla riga di comando | gira solo in locale, come la dashboard |

### 4. Sicurezza

| Punto | Regola |
|---|---|
| Rete | la dashboard ascolta solo su `127.0.0.1`: niente porte aperte, niente login da gestire |
| Supabase | un ruolo **in sola lettura** sullo schema `monitoraggio`, credenziali nel `.env` locale (mai nel repo) |
| GitHub | un token *fine-grained* limitato a `bynca-etl` e `bynca-collettore`, con permessi su contenuti e pull request e niente amministrazione; le regole di protezione dei rami restano valide |
| Modello | Claude riceve solo i campi della copia (messaggi d'errore già tagliati dall'ADR 0006) e il codice dei repo Bynca; nessun dato personale |
| SDK di cloud | vietati nel repo, come per il collettore: un test lo controlla |

### 5. Che cosa serve dagli altri repo

| Repo | Cosa | Quando |
|---|---|---|
| `bynca-etl` | negli eventi `run.*` e nella tabella `monitoraggio.eventi`: **origine** (`etl` o `collettore`) e **comando**, per sapere dove sta la causa | issue a parte, prima del curator |
| `bynca-collettore` | cartella `docs/adr/` per gli ADR di ottimizzazione del collettore | con il primo caso del collettore |
| entrambi | etichetta `curator` | all'avvio |

## Conseguenze

- Il quadro delle run si vede anche se il cloud è bloccato, purché la copia abbia girato prima; con un altro cloud basta rifare la copia dell'ADR 0006, la dashboard non cambia.
- Finché la copia del monitoraggio non gira su TEST (#84, AC8, ferma per il blocco di GCP), la dashboard si sviluppa su dati di prova nello schema `monitoraggio`.
- **Costi:** nessun servizio nuovo nel cloud. Il curator spende per Claude a ogni giro; il tetto per giro lo fissa la persona prima della prima chiamata reale.
- La dashboard non è raggiungibile da altri: chi vuole vederla deve lanciarla. Se un giorno serve online, la strada è l'opzione C o un servizio con login, con un ADR nuovo.
- Gli ADR proposti dal curator possono essere molti: la soglia e il massimo di PR per giro si regolano dalla configurazione.

## Come si torna indietro

- Il repo si archivia senza effetti: non scrive da nessuna parte se non nelle PR in bozza, che si chiudono.
- Da Streamlit a Grafana: le viste di `monitoraggio` restano la fonte; cambia solo chi le disegna.
- Dal curator con Claude Code all'Agent SDK: cambia chi esegue i passi 4 e 5; raggruppamento, registro su GitHub e regole restano.
