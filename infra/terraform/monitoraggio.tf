# Copia del monitoraggio su un Supabase dedicato (ADR 0006, #84): un Cloud Run job ogni 10 minuti,
# in sola lettura su GCP, che scrive sullo schema db/monitoraggio.sql. Le run non lo chiamano mai.
# Job, Scheduler e alert esistono solo con monitoraggio_attivo = true: prima la persona crea il
# progetto Supabase, esegue lo schema e carica il secret (docs/monitoraggio-supabase.md).

locals {
  monitoraggio_job = "egm-mini-etl-monitoraggio"

  # Un valore per ora intera: la finestra [1h] finisce all'ora letta (src/etl/monitoraggio/gcp.py).
  misure_stabilita = {
    "5xx"              = "sum(increase(run_googleapis_com:request_count{monitored_resource=\"cloud_run_revision\",service_name=\"${var.service_name}\",response_code_class=\"5xx\"}[1h])) or vector(0)"
    "errori_scheduler" = "sum(increase(logging_googleapis_com:user_${replace(google_logging_metric.scheduler_attempts.name, "/", "_")}{codice!~\"2..\"}[1h])) or vector(0)"
    "task_in_coda_max" = "max(max_over_time(cloudtasks_googleapis_com:queue_depth{monitored_resource=\"cloud_tasks_queue\",queue_id=~\"etl-.*\"}[1h])) or vector(0)"
    "durata_p95_ms"    = "histogram_quantile(0.95, sum by (le) (increase(logging_googleapis_com:user_${replace(google_logging_metric.run_duration.name, "/", "_")}_bucket{monitored_resource=\"cloud_run_revision\"}[1h])))"
  }

  alert_policies = [
    google_monitoring_alert_policy.run_failed,
    google_monitoring_alert_policy.runs_skipped,
    google_monitoring_alert_policy.run_slow,
    google_monitoring_alert_policy.no_success,
    google_monitoring_alert_policy.queue_growing,
    google_monitoring_alert_policy.http_5xx,
    google_monitoring_alert_policy.scheduler_failed,
  ]
}

resource "google_service_account" "monitoraggio" {
  account_id   = "egm-mini-etl-monitoraggio"
  display_name = "EGM Mini ETL copia del monitoraggio (sola lettura)"
}

resource "google_project_iam_member" "monitoraggio_legge" {
  for_each = toset([
    "roles/logging.viewAccessor", # il bucket cronistoria-run
    "roles/datastore.viewer",     # Firestore runs
    "roles/monitoring.viewer",    # metriche, costi, incidenti
  ])

  project = var.project_id
  role    = each.key
  member  = "serviceAccount:${google_service_account.monitoraggio.email}"
}

# Indirizzo del Supabase di monitoraggio, password del ruolo monitoraggio_scrittore compresa.
resource "google_secret_manager_secret" "monitoraggio_database_url" {
  secret_id = "monitoraggio-database-url"

  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }

  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_iam_member" "monitoraggio_legge_url" {
  secret_id = google_secret_manager_secret.monitoraggio_database_url.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.monitoraggio.email}"
}

resource "google_cloud_run_v2_job" "monitoraggio" {
  count = var.monitoraggio_attivo ? 1 : 0

  name                = local.monitoraggio_job
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1
    template {
      service_account = google_service_account.monitoraggio.email
      max_retries     = 0 # il giro dopo recupera da dove era rimasto
      timeout         = "300s"

      containers {
        # alla creazione la stessa immagine del servizio; dopo la aggiorna il workflow di deploy
        image   = google_cloud_run_v2_service.api.template[0].containers[0].image
        command = ["python", "-m", "etl.monitoraggio"]

        resources {
          limits = { cpu = "1", memory = "512Mi" } # come il servizio: vale la formula di costi.tf
        }

        env {
          name  = "GCP_PROJECT_ID"
          value = var.project_id
        }
        env {
          name  = "MONITORAGGIO_CRONISTORIA"
          value = "projects/${var.project_id}/locations/${var.region}/buckets/${google_logging_project_bucket_config.cronistoria.bucket_id}/views/_AllLogs"
        }
        env {
          name  = "MONITORAGGIO_FLUSSI"
          value = jsonencode({ for nome, f in local.flussi : nome => { orario = f.orario, quando = f.quando } })
        }
        env {
          name  = "MONITORAGGIO_COSTI" # le stesse formule della dashboard dei costi
          value = jsonencode(local.eur_30_giorni)
        }
        env {
          name  = "MONITORAGGIO_MISURE"
          value = jsonencode(local.misure_stabilita)
        }
        env {
          name  = "MONITORAGGIO_RUNBOOK"
          value = jsonencode({ for p in local.alert_policies : p.display_name => regex("https://[^ ]+#[\\w-]+", p.documentation[0].content) })
        }
        env {
          name = "MONITORAGGIO_DATABASE_URL"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.monitoraggio_database_url.secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].template[0].containers[0].image, client, client_version]
  }

  depends_on = [google_secret_manager_secret_iam_member.monitoraggio_legge_url]
}

# Lo Scheduler lancia il job con l'account che già lancia i flussi.
resource "google_cloud_run_v2_job_iam_member" "monitoraggio_scheduler" {
  count = var.monitoraggio_attivo ? 1 : 0

  name     = google_cloud_run_v2_job.monitoraggio[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.scheduler_invoker.email}"
}

# Il workflow di deploy aggiorna l'immagine del job.
resource "google_cloud_run_v2_job_iam_member" "monitoraggio_deploy" {
  count = var.monitoraggio_attivo ? 1 : 0

  name     = google_cloud_run_v2_job.monitoraggio[0].name
  location = var.region
  role     = "roles/run.developer"
  member   = "serviceAccount:${google_service_account.deploy.email}"
}

resource "google_service_account_iam_member" "deploy_acts_as_monitoraggio" {
  service_account_id = google_service_account.monitoraggio.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.deploy.email}"
}

resource "google_cloud_scheduler_job" "monitoraggio" {
  count = var.monitoraggio_attivo ? 1 : 0

  name        = local.monitoraggio_job
  description = "Copia del monitoraggio su Supabase, ogni 10 minuti (ADR 0006)"
  schedule    = "*/10 * * * *"
  time_zone   = "Europe/Rome"
  region      = var.region

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${local.monitoraggio_job}:run"

    oauth_token {
      service_account_email = google_service_account.scheduler_invoker.email
    }
  }

  depends_on = [google_cloud_run_v2_job_iam_member.monitoraggio_scheduler]
}

resource "google_monitoring_alert_policy" "monitoraggio_fermo" {
  count = var.monitoraggio_attivo ? 1 : 0

  display_name          = "EGM Mini ETL · Copia del monitoraggio ferma"
  combiner              = "OR"
  severity              = "WARNING"
  notification_channels = local.notify

  conditions {
    display_name = "nessun giro riuscito in 30 minuti"
    condition_absent {
      filter   = "metric.type=\"run.googleapis.com/job/completed_execution_count\" AND resource.type=\"cloud_run_job\" AND resource.label.job_name=\"${local.monitoraggio_job}\" AND metric.label.result=\"succeeded\""
      duration = "1800s"
      aggregations {
        alignment_period     = "600s"
        per_series_aligner   = "ALIGN_SUM"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }
  documentation {
    content   = "L'app di monitoraggio non riceve dati nuovi. Le run non ne risentono. Runbook: ${var.runbook_url}#copia-del-monitoraggio-ferma"
    mime_type = "text/markdown"
  }
}
