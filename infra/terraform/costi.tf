# Dashboard dei costi (#62): consumi misurati da Cloud Monitoring per i prezzi di listino.
# È una stima, al netto di IVA: il conto ufficiale è la fatturazione di Google.
# Per aggiornare un prezzo, o aggiungere un modello, si cambia solo la tabella qui sotto.

locals {
  eur_per_usd = 0.924 # cambio BCE dell'11 dicembre 2026

  # Dollari per milione di token, endpoint europeo (global costa il 10% in meno). L'output comprende il ragionamento.
  # https://cloud.google.com/vertex-ai/generative-ai/pricing
  prezzi_gemini = {
    # prezzo di lancio fino al 31 dicembre 2026, poi raddoppia: il nuovo vale dal primo apply del 2027
    "gemini-3.8-flash" = (
      timecmp(plantimestamp(), "2027-01-01T00:00:00Z") < 0 ? { input = 0.825, output = 4.125 } : { input = 1.65, output = 8.25 }
    )
    "gemini-3.5-flash"      = { input = 1.65, output = 9.9 }
    "gemini-3.5-flash-lite" = { input = 0.33, output = 2.75 }
    "gemini-3.1-flash-lite" = { input = 0.275, output = 1.65 }
  }

  # Nelle formule qui sotto FINESTRA è il periodo: "24h", "30d" o quello scelto sul grafico.
  token = "aiplatform_googleapis_com:publisher_online_serving_token_count{monitored_resource=\"aiplatform.googleapis.com/PublisherModel\""

  eur_gemini = "(${join(" or ", flatten([
    for modello, prezzo in local.prezzi_gemini : [
      for tipo, usd in prezzo :
      "sum by (model_user_id, type) (increase(${local.token},model_user_id=\"${modello}\",type=\"${tipo}\"}[FINESTRA])) * ${usd * local.eur_per_usd / 1000000}"
    ]
  ]))})"

  # servizio e job della copia del monitoraggio (monitoraggio.tf): stessa vCPU e memoria, stessa quota
  # (monitored_resource vuole un nome esatto, niente regex)
  secondi_run = "(${join(" + ", [for r in ["cloud_run_revision", "cloud_run_job"] : "(sum(increase(run_googleapis_com:container_billable_instance_time{monitored_resource=\"${r}\"}[30d])) or vector(0))"])})"

  # Euro negli ultimi 30 giorni, oltre le quote gratuite. Prezzi per europe-west1.
  # Manca Artifact Registry (centesimi): la sua misura conta più volte le parti comuni delle immagini.
  # Mancano le copie di Firestore (copie.tf): Monitoring non le misura; 0,03 $ per GiB al mese su database da pochi MB
  # fanno meno di un centesimo. Il ripristino costa 0,20 $ per GiB, una volta sola.
  eur_30_giorni = {
    "Modelli Gemini" = "sum(${replace(local.eur_gemini, "FINESTRA", "30d")})"
    # una vCPU e mezzo GiB, come in main.tf; gratis 180.000 secondi di vCPU e 360.000 GiB-secondi al mese
    "Cloud Run (programma)" = "(clamp_min(${local.secondi_run} - 180000, 0) * 0.000024 + clamp_min(${local.secondi_run} * 0.5 - 360000, 0) * 0.0000025) * ${local.eur_per_usd}"
    # la quota gratuita vale per un database solo, (default): gli altri pagano tutto
    "Firestore (cache)"       = "(sum(increase(firestore_googleapis_com:document_read_ops_count{database_id!=\"(default)\"}[30d])) * 0.0000003 + sum(increase(firestore_googleapis_com:document_write_ops_count{database_id!=\"(default)\"}[30d])) * 0.0000009) * ${local.eur_per_usd}"
    "Cloud Storage (file)"    = "sum(last_over_time(storage_googleapis_com:storage_total_bytes{monitored_resource=\"gcs_bucket\"}[2d])) / 1073741824 * 0.02 * ${local.eur_per_usd}"
    "Scheduler (oltre 3 job)" = "vector(${max(0, length(local.flussi) + (var.monitoraggio_attivo ? 1 : 0) - 3) * 0.1 * local.eur_per_usd})"
    "Log (oltre 50 GiB)"      = "clamp_min(sum(increase(logging_googleapis_com:billing_bytes_ingested[30d])) / 1073741824 - 50, 0) * 0.5 * ${local.eur_per_usd}"
  }

  eur_per_voce = join(" or ", [
    for voce, formula in local.eur_30_giorni : "label_replace((${formula}) or vector(0), \"voce\", \"${voce}\", \"\", \"\")"
  ])
}

resource "google_monitoring_dashboard" "costi" {
  dashboard_json = templatefile("${path.module}/dashboard_costi.json.tftpl", {
    # jsonencode mette le virgolette e protegge quelle dentro le formule
    eur_24h          = jsonencode("round(sum(${replace(local.eur_gemini, "FINESTRA", "24h")}) or vector(0), 0.001)")
    eur_gemini_30d   = jsonencode("round(${local.eur_30_giorni["Modelli Gemini"]} or vector(0), 0.001)")
    eur_totale       = jsonencode("round(sum(${local.eur_per_voce}), 0.001)")
    eur_per_voce     = jsonencode("sort_desc(round(${local.eur_per_voce}, 0.001))")
    eur_per_modello  = jsonencode("sum by (model_user_id) (${replace(local.eur_gemini, "FINESTRA", "$${__interval}")})")
    modelli_30d      = jsonencode("sort_desc(round(sum by (model_user_id, type) (${replace(local.eur_gemini, "FINESTRA", "30d")}), 0.001))")
    token            = jsonencode("sum by (model_user_id, type) (increase(${local.token}}[$${__interval}]))")
    senza_prezzo     = jsonencode("sum(increase(${local.token},model_user_id!~\"${join("|", keys(local.prezzi_gemini))}\"}[30d])) or vector(0)")
    run_gratis       = jsonencode("round(${local.secondi_run} / 1800, 0.01) or vector(0)")
    letture_gratis   = jsonencode("round(sum(increase(firestore_googleapis_com:document_read_ops_count{database_id=\"(default)\"}[24h])) / 50000 * 100, 0.01) or vector(0)")
    scritture_gratis = jsonencode("round(sum(increase(firestore_googleapis_com:document_write_ops_count{database_id=\"(default)\"}[24h])) / 20000 * 100, 0.01) or vector(0)")
    project_id       = var.project_id
  })
}
