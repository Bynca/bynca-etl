# Flussi

[← README](../README.md)

Un programma solo, lanciato con configurazioni e orari diversi. Per ora i dati sono simulati (#57).

| Flusso | Quando (ora italiana) | Cosa fa |
|---|---|---|
| `prezzi` | ogni 15 minuti, 9–18, lun–ven | raccoglie i prezzi |
| `comunicati` | ogni 15 minuti, 7–20 | raccoglie i comunicati |
| `giornaliero` | alle 6 | raccoglie i dati delle società |
| `recupero` | ogni mezz'ora | rilancia quello che è rimasto indietro |
| `main` | a ogni rilascio | la prova finale del deploy |

## Cambiare un orario o aggiungere un flusso

Si modifica **solo la tabella** in cima a [`infra/terraform/flussi.tf`](../infra/terraform/flussi.tf), con una PR. Code, orari e dashboard si aggiornano da soli.

Togliere un flusso, invece, cancella delle risorse: la pipeline si ferma e [l'apply va lanciato a mano](ambienti-e-rilascio.md#se-il-deploy-si-ferma-con-il-piano-cancella-risorse).

## La cascata: prima si raccoglie, poi si carica

```mermaid
sequenceDiagram
  participant S as Scheduler
  participant R as Raccolta (prezzi)
  participant A as Archivio
  participant L as Caricamento (prezzi-load)
  participant D as Database
  S->>R: 10:15, lancia "prezzi"
  R->>A: salva i file, dati.json per ultimo
  R->>L: mette in coda il caricamento
  Note over R: si chiude, senza aspettare
  L->>A: legge dati.json
  L->>D: scrive tutto in una volta
```

1. **La raccolta** salva i file nell'archivio. `dati.json` è l'ultimo: se c'è, la raccolta è completa.
2. **Poi lancia il caricamento**, `<flusso>-load`, e solo allora si chiude.
3. **Il caricamento** legge `dati.json` e scrive nel database: o tutto, o niente.

Ogni flusso ha la sua coda, quindi uno lento non blocca gli altri. I caricamenti usano tutti la stessa, `etl-load`: il database non riceve mai due scritture insieme.

## Se qualcosa va storto

| Succede | Cosa fa il sistema | Cosa fai tu |
|---|---|---|
| La raccolta fallisce | Riprova fino a 3 volte, da capo. Il caricamento non parte | Se resta ❌: decidi se rilanciarla. **Raccogliere costa crediti**, quindi non lo fa da solo |
| Il caricamento fallisce | Riprova 3 volte, solo lui. Poi ci pensa `recupero`, fino a 10 tentativi | Niente, se diventa ✅ |
| Il programma muore a metà | Dopo 25 minuti `recupero` se ne accorge, la segna come fallita e la rilancia | Niente, se diventa ✅ |
| La raccolta dura più di 15 minuti | La successiva dello stesso flusso aspetta; oltre 15 minuti si salta | Se succede spesso: [Run lenta](runbook.md#run-lenta) |
| Un caricamento arriva in ritardo | Le righe finiscono al loro posto nello storico: il valore di adesso non cambia | Niente |
| La stessa run parte due volte | I file ci sono già, quindi non si raccoglie di nuovo; le righe già presenti non si riscrivono | Niente |

## Rilanciare a mano

```bash
URL=$(terraform -chdir=infra/terraform output -raw cloud_run_url)
curl -X POST "$URL/runs" -H "Authorization: Bearer $(gcloud auth print-identity-token)" \
  -H 'content-type: application/json' \
  -d '{"flow": "prezzi", "slot": "2026-12-11T09:15:00Z", "force": true}'
```

Lo `slot` è in UTC: è la parte della `run_key` dopo la `@`. Per rilanciare solo il caricamento, `"flow": "prezzi-load"`. Per rifare davvero una raccolta bisogna prima cancellarne la cartella dall'archivio.
