resource "google_project_service" "apis" {
  for_each = toset([
    "artifactregistry.googleapis.com",
    "run.googleapis.com",
    "cloudscheduler.googleapis.com",
    "iam.googleapis.com",
  ])

  service            = each.key
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "repo" {
  location      = var.region
  repository_id = var.repo_name
  description   = "Immagini Docker per EGM Mini ETL"
  format        = "DOCKER"

  depends_on = [google_project_service.apis]
}

resource "google_service_account" "etl_runtime" {
  account_id   = "egm-mini-etl-runtime"
  display_name = "EGM Mini ETL Runtime SA"
}

resource "google_cloud_run_v2_service" "api" {
  name     = var.service_name
  location = var.region

  template {
    service_account = google_service_account.etl_runtime.email

    containers {
      image = var.image_url

      ports {
        container_port = 8000
      }

      env {
        name  = "APP_ENV"
        value = "gcp"
      }
      env {
        name  = "LOG_LEVEL"
        value = "INFO"
      }
      env {
        name  = "QUEUE_BACKEND"
        value = "memory"
      }
      env {
        name  = "STORE_BACKEND"
        value = "sqlite"
      }
      env {
        name  = "SQLITE_PATH"
        value = "/tmp/egm_mini_etl.db"
      }
    }
  }

  # L'immagine viene aggiornata dal workflow di deploy (GitHub Actions), non da Terraform.
  lifecycle {
    ignore_changes = [template[0].containers[0].image, client, client_version, scaling]
  }

  depends_on = [google_project_service.apis]
}

# Servizio privato: solo lo Scheduler può invocarlo, con token OIDC.
resource "google_service_account" "scheduler_invoker" {
  account_id   = "egm-mini-etl-scheduler"
  display_name = "EGM Mini ETL Scheduler Invoker SA"
}

resource "google_cloud_run_v2_service_iam_member" "scheduler_invoker" {
  name     = google_cloud_run_v2_service.api.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.scheduler_invoker.email}"
}

resource "google_cloud_scheduler_job" "ingest_job" {
  name        = "egm-mini-etl-schedule"
  description = "Invia job periodici verso POST /jobs"
  schedule    = var.schedule_cron
  time_zone   = "Europe/Rome"
  region      = var.region

  http_target {
    http_method = "POST"
    uri         = "${google_cloud_run_v2_service.api.uri}/jobs"
    body = base64encode(jsonencode({
      perimeter                = "egm-gcp"
      tickers                  = ["EGM1", "EGM2", "EGM3"]
      simulate_transient_error = false
    }))
    headers = {
      "Content-Type" = "application/json"
    }

    oidc_token {
      service_account_email = google_service_account.scheduler_invoker.email
      audience              = google_cloud_run_v2_service.api.uri
    }
  }

  depends_on = [
    google_project_service.apis,
    google_cloud_run_v2_service.api,
  ]
}

# WIF (pool github-actions-pool, SA egm-mini-etl-deploy) è gestito fuori da Terraform via gcloud.
