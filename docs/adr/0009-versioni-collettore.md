# ADR 0009 · Versioni del collettore: tag, accesso con deploy key e versione visibile in ogni ambiente

- **Stato:** accettato il 2026-12-18, approvazione su [#100](https://github.com/Bynca/bynca-etl/pull/100)
- **Data:** 2026-12-18
- **Issue:** [#98](https://github.com/Bynca/bynca-etl/issues/98)
- **Rapporto con gli altri ADR:** completa l'[ADR 0007](0007-collettore-contratto-portabilita.md) (opzione A, il collettore come libreria) su come si distribuisce e come si sceglie la versione. Prende il posto della riga dell'ADR 0007 «token in CI» con una deploy key. Il contratto del collettore non cambia.

## In breve

- Il collettore esce in **versioni numerate** `vX.Y.Z`. Ogni versione ha un tag, una release su GitHub e una sezione nel CHANGELOG.
- `bynca-etl` installa **una versione precisa** (il tag), non l'ultimo commit di `main`. Passare a un'altra versione richiede una PR su `bynca-etl`.
- Il repo privato si legge con una **deploy key in sola lettura**, non con un token personale.
- La versione che gira in ogni ambiente si vede da **`/health`** e da **ogni evento `run.*`** del collettore, quindi anche nella dashboard di `bynca-controllo`.

## Contesto

- Con l'ADR 0007 `bynca-etl` installa il collettore da GitHub. La prima prova (PR #99) punta al ramo `main`: `uv.lock` fissa un commit, ma nessuno sa leggere «quale versione» è senza risalire ai commit.
- Servono risposte semplici: che versione gira su TEST? E su PROD? Da quale versione sono iniziati questi errori? Come torno alla versione di prima?
- Per leggere il repo privato la CI ha bisogno di una credenziale. Un token personale dipende da un account e scade.
- Dopo la sospensione di GCP del 13/12/2026, l'ADR 0007 ha deciso che il collettore non dipende dal cloud. La sua distribuzione non deve rimettere quella dipendenza.

## Opzioni

| Opzione | Come | Pro | Contro | Esito |
|---|---|---|---|---|
| A. Ramo `main` e token personale | `branch = "main"`, token dell'utente nei secret | già fatto | versione non leggibile, ogni merge del collettore entra al primo `uv lock`; il token dipende da una persona e scade | scartata |
| **B. Tag e deploy key** | `tag = "vX.Y.Z"`, deploy key in sola lettura sul repo del collettore | versione chiara, nessun servizio in più, tutto resta su GitHub, la chiave apre un solo repo e non scade | la versione si cambia a mano con una PR | **scelta** |
| C. Registry di pacchetti | Artifact Registry di GCP (GitHub Packages non supporta Python) | `bynca-collettore==0.2.0` come una libreria pubblica | la CI e chi sviluppa in locale devono autenticarsi su GCP; un workflow di pubblicazione in più; se GCP si blocca non si costruisce più niente | scartata; si rivaluta se un giorno servisse distribuire il collettore a più progetti |

## Decisione

### 1. Versioni del collettore

| Regola | Come |
|---|---|
| Numero | [SemVer](https://semver.org/lang/it/): `MAJOR` se cambia il contratto (`Richiesta`, `Esito`, errori, percorsi dei file); `MINOR` per un comando nuovo o un comportamento nuovo compatibile; `PATCH` per correzioni |
| Dove sta | Lo stesso numero in tre posti: `version` in `pyproject.toml`, il titolo della sezione del CHANGELOG e il tag `vX.Y.Z` |
| Chi rilascia | Il tag si crea da `main`, dopo il merge, con il via della persona. Una release su GitHub riporta la sezione del CHANGELOG |
| Mai riscrivere | Un tag pubblicato non si sposta e non si cancella: una correzione è una versione nuova |

### 2. Quale versione usa `bynca-etl`

- In `pyproject.toml`: `bynca-collettore = { git = "ssh://git@github.com/Bynca/bynca-collettore", tag = "vX.Y.Z" }`. `uv.lock` fissa anche il commit del tag.
- Si aggiorna con una PR su `bynca-etl`: si cambia il tag, si esegue `uv lock --upgrade-package bynca-collettore` e la CI prova la nuova versione. La PR riporta le righe del CHANGELOG del collettore.
- Si torna indietro con una PR che rimette il tag precedente.

### 3. Accesso al repo privato

| Dove | Credenziale |
|---|---|
| CI e Deploy di `bynca-etl` | deploy key **in sola lettura** sul repo `bynca-collettore`. La parte privata sta nel secret `COLLETTORE_DEPLOY_KEY` di GitHub Actions |
| PR di Dependabot su `bynca-etl` | lo stesso secret, tra i secret di Dependabot, così la CI di quelle PR installa il collettore |
| Immagine Docker | la chiave entra nella build solo con `--mount=type=ssh`; non resta in nessun livello, e un passo della CI lo controlla |
| In locale | la chiave SSH personale di chi sviluppa, con accesso al repo |

La chiave si genera in locale e la parte privata va direttamente nei secret con `gh secret set`: non passa per la chat e non resta su disco.

### 4. La versione si vede in ogni ambiente

| Dove | Cosa |
|---|---|
| `GET /health` | `"collettore": "X.Y.Z"`, letta dal pacchetto installato (`importlib.metadata`) |
| Eventi `run.*` del collettore | campo `versione_collettore`, accanto a `origine` e `comando` |
| Supabase di monitoraggio | colonna `versione_collettore` in `monitoraggio.eventi` (nello script unico `db/monitoraggio.sql`) |
| `bynca-controllo` | la versione accanto a ogni run e a ogni problema |

### 5. Da TEST a PROD

- TEST riceve una versione nuova al merge della PR che cambia il tag: la porta il Deploy, come ogni altra modifica.
- PROD, quando ci sarà ([#8](https://github.com/Bynca/bynca-etl/issues/8)), riceve la stessa immagine già provata su TEST, quindi la stessa versione del collettore. In ogni ambiente la versione si legge da `/health`.

## Conseguenze

- Un merge su `main` del collettore non entra mai da solo in TEST o in PROD: serve sempre la PR che alza il tag.
- Il CHANGELOG del collettore diventa la nota di rilascio: ogni PR del collettore aggiunge la sua riga, come in `bynca-etl`.
- Se la deploy key viene tolta, la CI di `bynca-etl` fallisce all'installazione. L'immagine che gira resta quella di prima.
- Il secret `COLLETTORE_TOKEN` previsto all'inizio in PR #99 non serve più.

## Come si torna indietro

- **A una versione precedente del collettore**: una PR che rimette il tag precedente.
- **A un registry**: cambia solo la riga `[tool.uv.sources]` e la credenziale in CI. Tag, numeri e visibilità restano.
- **Al token**: si torna all'URL `https://` con un token in sola lettura al posto della deploy key.
