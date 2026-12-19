# Changelog

Le modifiche rilevanti del progetto, dalla più recente. Formato [Keep a Changelog](https://keepachangelog.com/it-IT/1.1.0/), versioni [SemVer](https://semver.org/lang/it/).

Ogni PR che cambia un comportamento aggiunge **una riga** in "Non rilasciato": cosa cambia per chi usa o gestisce il servizio, più il numero della issue. I dettagli stanno nella PR. Al primo tag `vX.Y.Z` (#11) la sezione prende il numero di versione.

## [Non rilasciato]

### Aggiunto

**Run**
- Run in serie su Cloud Tasks e registrate su Firestore: lo stesso slot non parte due volte, `force` rilancia una run chiusa (#2).

**Dati**
- Il flusso `main` raccoglie con `bynca-collettore` (comando `prova`) e il suo caricamento controlla il manifest; solo un errore temporaneo del collettore si ritenta. Installata la versione `v0.1.0`, letta con una deploy key in sola lettura; la versione si vede in `/health` e negli eventi (#98).
- Prova: la raccolta salva i file nell'archivio e lancia il caricamento, che scrive su Postgres. Se il database non risponde si ritenta solo il caricamento. Dati simulati (#53).
- Archivio permanente per i file del crawler, usabile come una normale cartella (`FILES_DIR`) (#45).
- Copia giornaliera dei database Firestore `(default)` e `crawler`, tenuta 7 giorni, con la procedura di ripristino nel runbook (#66).

**Osservabilità**
- Copia del monitoraggio accesa: per ora va nello schema `monitoraggio` del Supabase di laboratorio, non in un progetto dedicato (#84).
- Copia del monitoraggio delle run su un Supabase dedicato, ogni 10 minuti, per l'app di monitoraggio: schema `db/monitoraggio.sql`, job e alert spenti finché `monitoraggio_attivo` non è `true` (#84).
- Cronistoria delle run: ogni run e ogni tentativo resta 10 anni, in una tabella della dashboard e in SQL da Log Analytics (#71).
- Dashboard dei costi: spesa stimata in euro, per voce e per modello Gemini; quote gratuite usate in percentuale, con il simbolo % (#62).
- Dashboard `EGM Mini ETL`: numeri delle ultime 24 ore, grafici e tabelle per run, problemi con la causa (#5).
- Sette alert via email, ognuno con il link al runbook (#4).
- Log con `run_key` e `correlation_id` su ogni riga della run, collegati alla richiesta; errori raggruppati in Error Reporting (#3, #20).
- Campo `error_type` nei log degli errori (#5).
- Gli eventi `run.*` e la tabella `monitoraggio.eventi` dicono da dove vengono (`origine`) e quale comando girava (`comando`), per il curator di `bynca-controllo` (#95).

**Infrastruttura e rilascio**
- Script SQL idempotenti: installare o aggiornare uno schema vuol dire rieseguire lo script intero, senza `alter` a parte; la CI lo prova da zero e da `main` (#101).
- Archivio pronto per il collettore: le copie delle pagine del giorno si cancellano dopo 8 giorni, il resto resta (#67).
- Chiave di Gemini Decision: Cloud Run la riceve da Secret Manager (`GEMINI_API_KEY`), legata a un account senza ruoli (#64).
- Sicurezza: GitHub blocca i push con un secret, Dependabot propone gli aggiornamenti ogni settimana, il container non gira più come amministratore, librerie aggiornate (#44).
- Pronti per il crawler i modelli Gemini e un database Firestore per la cache delle risposte; come collegarsi è in `docs/sviluppo.md` (#60).
- Le chiavi dell'app stanno in Secret Manager, a partire da quella di crawl4ai; la procedura è in `docs/sviluppo.md` (#13).
- `terraform apply` automatico dopo il merge, con il piano come commento sulla PR e un controllo settimanale delle modifiche fatte a mano; se il piano cancella risorse la pipeline si ferma (#21).
- Deploy automatico su TEST dopo ogni merge, con una prova finale: il servizio risponde e una run vera finisce bene (#10).
- Stato di Terraform su GCS, con le versioni (#6).
- La pipeline usa tre identità con i permessi minimi; deploy e `apply` solo da `main` (#7).
- `main` protetto: si entra solo con una PR e la CI verde (#12).

**Documentazione**
- README: la web app `bynca-fe` nella mappa dei repository (#103).
- README breve, una pagina per argomento in `docs/` e `CONTRIBUTING.md` (#5, #23).
- ADR 0001–0004 (#1, #17, #18, #19) e licenze dei componenti di terzi.
- README aggiornato con la copia di Firestore e il monitoraggio su Supabase attivi; nel runbook come chiudere un alert rimasto aperto dopo un fermo lungo (#66, #84).
- README e Osservabilità rimandano a `bynca-controllo`, la dashboard locale con il curator (#90).
- Deciso con l'ADR 0009: il collettore esce in versioni numerate, `bynca-etl` ne installa una precisa e la versione si vede in `/health` e negli eventi (#98).
- README con la mappa dei repository (etl, collettore, controllo, vademecum) e il diagramma con collettore e monitoraggio; `uv sync` richiede l'accesso al collettore privato (#103).
- ADR 0007: il collettore decide con Jev via TypeSafe, Gemini Decision scartato come secondo fornitore (modifica del 18/12); skill `etl-pipeline-dev` con il collettore (#103).
- ADR 0010: la cascata regole → modello decisionale → modello AI, con il modello AI spento finché la persona non lo accende; Snapshot in `bynca-etl`; il punto 6 dell'ADR 0007 non dice più «Gemini tolto» (#107).
- ADR 0007, nota del 19/12: il contratto dei dati del collettore è `egm-collettore/2.2`; il trasformatore sta nel caricamento di bynca-etl (#69).
- ADR 0011 di bynca-etl proposto: il percorso Pre-IPO passa da una coda nel database della web app a un flusso `pre-ipo` di bynca-etl. L'EGA crea la società e il deal in bozza; l'ETL completa con documenti, proposte, bozza dello Snapshot ed esito, senza creare; la web app non chiama l'ETL (#112).

### Modificato
- Tolto il vecchio flusso per `docker compose` (`POST /jobs`, worker su Redis, store SQLite) e i campi rimasti senza uso; in locale si usa `POST /runs`.
- Python 3.13 ovunque: immagine Docker, CI e sviluppo in locale (`.python-version`); GitHub Actions alle versioni nuove (#48, #50).
- Deciso dove vanno i dati: file e registro su Google, dati finali nel Supabase della webapp (ADR 0005, #22).
- Deciso che il collettore vive nel repo `bynca-collettore`, con comandi da massimo 10 minuti e un contratto che non dipende dal cloud; il suo stato fra le run sta in file, non nel database Firestore `crawler` (ADR 0007, #88).
- Deciso un repo a parte, `bynca-controllo`, con una dashboard e un agente curator che girano solo in locale e leggono il monitoraggio su Supabase; il curator apre solo PR in bozza con bozze di ADR (ADR 0008, #90).
- Più flussi con orari diversi, da una tabella sola (`infra/terraform/flussi.tf`); `recupero` rilancia da solo i caricamenti falliti e le run interrotte. La dashboard mostra lo stato di ogni flusso e si può filtrare su uno (#57).
- Orari: si salva in UTC, si ragiona e si mostra in ora italiana. La dashboard dice se un guasto si è risolto da solo e perché (#53).
- Lo Scheduler chiama `POST /runs` invece di `POST /jobs`; Cloud Run ha 20 minuti di tempo massimo (#2).
- Un lancio manuale dello Scheduler non occupa più lo slot successivo (evento `run.manual`); gli slot sono arrotondati al minuto (#28).
- Una richiesta doppia è `run.duplicate`, non più `run.skipped` (#20).
- Tutte le risorse GCP da Milano (`europe-west8`) al Belgio (`europe-west1`), dove c'è Cloud Tasks (#2).
- Il repository è pubblico, `Bynca/bynca-etl`, senza la storia precedente (#12).

### Corretto
- La copia del monitoraggio legge di nuovo costi, stabilità e alert da Cloud Monitoring, che prima rispondeva 403 per un'autorizzazione mancante (#84).

### Problemi noti
- Fonti e dati simulati, finché non si collega il collettore (#41).
- Una run fallita manda due email, "Run fallita" ed "Errori del servizio" (#4).
