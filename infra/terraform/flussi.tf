# I flussi: QUESTA TABELLA è l'unico punto da cambiare per aggiungerne uno o spostarne l'orario.
# Orari italiani, cambio dell'ora compreso. "argomenti" è quello che il flusso raccoglie.
# Ogni flusso ha la sua coda e, quando finisce, lancia il suo caricamento (<flusso>-load).

locals {
  flussi = {
    prezzi = {
      orario    = "*/15 9-17 * * 1-5"
      quando    = "ogni 15 minuti, 9–18, lun–ven"
      argomenti = ["prezzi"]
    }
    comunicati = {
      orario    = "*/15 7-19 * * *"
      quando    = "ogni 15 minuti, 7–20"
      argomenti = ["comunicati"]
    }
    giornaliero = {
      orario    = "0 6 * * *"
      quando    = "ogni giorno alle 6"
      argomenti = ["societa"]
    }
    # Non raccoglie: rilancia i caricamenti falliti e le run appese. Gira sempre, anche di notte,
    # quindi fa anche da segno di vita per l'alert "Nessuna run riuscita".
    recupero = {
      orario    = "5,35 * * * *"
      quando    = "ogni mezz'ora"
      argomenti = []
    }
  }
}

resource "google_cloud_scheduler_job" "flussi" {
  for_each = local.flussi

  name        = "etl-${each.key}"
  description = "Flusso ${each.key}: ${each.value.quando}"
  schedule    = each.value.orario
  time_zone   = "Europe/Rome"
  region      = var.region

  http_target {
    http_method = "POST"
    uri         = "${google_cloud_run_v2_service.api.uri}/runs"
    body = base64encode(jsonencode({
      flow   = each.key
      params = { argomenti = each.value.argomenti }
    }))
    headers = {
      "Content-Type" = "application/json"
    }

    oidc_token {
      service_account_email = google_service_account.scheduler_invoker.email
      audience              = google_cloud_run_v2_service.api.uri
    }
  }

  depends_on = [google_project_service.apis, google_cloud_tasks_queue.flussi]
}

# Una coda per flusso: uno lento non blocca gli altri, e lo stesso flusso non gira mai due volte insieme.
resource "google_cloud_tasks_queue" "flussi" {
  for_each = local.flussi

  name     = "etl-${each.key}"
  location = var.region

  rate_limits {
    max_concurrent_dispatches = 1
  }

  retry_config {
    max_attempts  = 3
    min_backoff   = "60s"
    max_backoff   = "300s"
    max_doublings = 2
  }

  depends_on = [google_project_service.apis]
}
