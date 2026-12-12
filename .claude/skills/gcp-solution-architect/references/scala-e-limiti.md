# Scala e limiti

> I numeri cambiano: prima di basare una decisione su un limite, verificalo sulla pagina "Quotas and limits" del servizio. Qui c'è l'ordine di grandezza e cosa fare quando ci si avvicina.

## Limiti che contano per una pipeline

| Servizio | Limite da conoscere (ordine di grandezza) | Cosa fare quando ci si avvicina |
|---|---|---|
| Cloud Run servizio | Timeout di richiesta fino a 60 minuti; concorrenza per istanza configurabile; istanze massime per servizio | Lavoro lungo → Cloud Run job; concorrenza 1 per lavoro pesante in CPU |
| Cloud Run job | Task paralleli per esecuzione; timeout per task fino a giorni; ritentativi per task | Dividi per indice (`CLOUD_RUN_TASK_INDEX`), ogni task idempotente |
| Cloud Tasks | Deadline del task HTTP fino a 30 minuti; dispatch al secondo e concorrenti per coda; conservazione dei task fino a 31 giorni | Più code per fonte; task più piccoli; deadline > durata p99 del lavoro |
| Pub/Sub | Consegna almeno una volta; ack deadline fino a 10 minuti; dimensione messaggio fino a 10 MB | Messaggi piccoli con puntatore al file su Storage; dead letter topic |
| Cloud Scheduler | Frequenza minima di un minuto | Sotto il minuto → evento o coda, non orario |
| Firestore | Scritture sostenute per singolo documento basse (circa una al secondo); crescita del traffico graduale su nuove collezioni (regola 500/50/5); transazioni con limite di documenti | Niente contatori su un documento solo; chiavi non sequenziali; un documento per run |
| Cloud Storage | Throughput per prefisso che cresce gradualmente; scritture sullo stesso oggetto limitate (circa una al secondo) | Nomi con impronta o hash all'inizio; un oggetto scritto una volta |
| API dei modelli | Richieste e token al minuto per progetto e modello | Coda con limite di dispatch; batch; cache |
| Postgres gestito | Connessioni massime | Pool (pgBouncer/Supavisor), poche istanze con più concorrenza invece di tante istanze |

## Ricette

| Problema | Ricetta |
|---|---|
| Una run supera la deadline del task | Spezza in sottotask idempotenti accodati dal primo (fan-out), oppure passa a Cloud Run job |
| Troppi elementi da elaborare in parallelo | Fan-out su Cloud Tasks con chiave per elemento; il fan-in lo fa un contatore distribuito o un controllo "tutti i file ci sono" |
| Una fonte esterna risponde 429 | Il limite sta nella coda della fonte; backoff con jitter; mai ritentare in un ciclo stretto nel codice |
| Il database è il collo di bottiglia | Scritture a lotti in una transazione; upsert per chiave naturale; aggiornare solo se l'impronta cambia (delta) |
| Run duplicate per ritentativi | Registro con creazione condizionale (`create` che fallisce se esiste) e lock con scadenza |
| Run rimaste appese | Lock con scadenza + flusso di recupero che le rilancia; alert su "run mancante" |
| Crescita dei costi dei log | Esclusioni sui log rumorosi; storico lungo solo per gli eventi `run.*` |
| Picco imprevisto | `max_instances` su Cloud Run e limiti delle code: meglio rallentare che far cadere le dipendenze |

## Passi di crescita tipici

| Scala | Forma |
|---|---|
| Decine di run al giorno, minuti l'una | Scheduler → Tasks → Cloud Run servizio; stato su Firestore; file su Storage |
| Migliaia di elementi per run | Fan-out di task per elemento o per gruppo; caricamento a lotti |
| Ore di calcolo o GB per run | Cloud Run job o Batch per la parte pesante; Workflows per legare i passi |
| TB, streaming, finestre temporali | Dataflow; BigQuery come archivio analitico |
| Molti team e molti DAG dipendenti | Composer, solo a questo punto |
