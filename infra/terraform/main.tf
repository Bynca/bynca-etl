resource "google_project_service" "apis" {
  for_each = toset([
    "artifactregistry.googleapis.com",
    "run.googleapis.com",
    "cloudscheduler.googleapis.com",
    "iam.googleapis.com",
    "cloudtasks.googleapis.com",
    "firestore.googleapis.com",
    "clouderrorreporting.googleapis.com",
    "secretmanager.googleapis.com",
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
    timeout         = "1200s" # allineato al dispatch_deadline dei task (ADR 0001)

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
      env {
        name  = "RUN_LEDGER_BACKEND"
        value = "firestore"
      }
      env {
        name  = "TASK_QUEUE_BACKEND"
        value = "cloudtasks"
      }
      env {
        name  = "GCP_PROJECT_ID"
        value = var.project_id
      }
      env {
        name  = "GCP_REGION"
        value = var.region
      }
      env {
        name  = "TASKS_INVOKER_SA"
        value = google_service_account.tasks_invoker.email
      }
      env {
        name  = "FILES_DIR"
        value = "/mnt/files"
      }
      env {
        name  = "PGSSLMODE" # la connessione al database è sempre cifrata
        value = "require"
      }
      env {
        name = "DATABASE_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.database_url.secret_id
            version = "latest"
          }
        }
      }
      env {
        name = "CRAWL4AI_API_KEY"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.crawl4ai_api_key.secret_id
            version = "latest"
          }
        }
      }

      volume_mounts {
        name       = "files"
        mount_path = "/mnt/files"
      }
    }

    volumes {
      name = "files"
      gcs {
        bucket        = google_storage_bucket.files.name
        mount_options = ["uid=1000", "gid=1000"] # l'utente del Dockerfile: di base scrive solo root
      }
    }
  }

  # Immagine ed etichette della revisione le aggiorna il workflow di deploy (GitHub Actions), non Terraform.
  lifecycle {
    ignore_changes = [
      template[0].containers[0].image, template[0].labels, client, client_version, scaling,
    ]
  }

  depends_on = [
    google_project_service.apis,
    google_secret_manager_secret_iam_member.runtime_reads_crawl4ai_api_key,
    google_secret_manager_secret_iam_member.runtime_reads_database_url,
    google_storage_bucket_iam_member.runtime_files,
  ]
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
  description = "Lancia la run del flusso main verso POST /runs (ADR 0001)"
  schedule    = var.schedule_cron
  time_zone   = "Europe/Rome"
  region      = var.region

  http_target {
    http_method = "POST"
    uri         = "${google_cloud_run_v2_service.api.uri}/runs"
    body = base64encode(jsonencode({
      flow = "main"
      params = {
        perimeter = "egm-gcp"
        tickers   = ["EGM1", "EGM2", "EGM3"]
      }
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

# --- Run serializzate: registro su Firestore e coda Cloud Tasks (ADR 0001) ---

resource "google_firestore_database" "default" {
  name                    = "(default)"
  location_id             = var.region # non modificabile dopo la creazione
  type                    = "FIRESTORE_NATIVE"
  delete_protection_state = "DELETE_PROTECTION_ENABLED"

  depends_on = [google_project_service.apis]
}

resource "google_cloud_tasks_queue" "etl_main" {
  name     = "etl-main"
  location = var.region

  rate_limits {
    max_concurrent_dispatches = 1 # mai due run in parallelo nello stesso flusso
  }

  retry_config {
    max_attempts  = 3
    min_backoff   = "60s"
    max_backoff   = "300s"
    max_doublings = 2
  }

  depends_on = [google_project_service.apis]
}

# Il caricamento nel database parte quando finisce la raccolta, con la sua coda (#53):
# se il database non risponde si ritenta solo lui.
resource "google_cloud_tasks_queue" "etl_load" {
  name     = "etl-load"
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

# Firma il token OIDC con cui Cloud Tasks chiama POST /tasks/{tipo}.
resource "google_service_account" "tasks_invoker" {
  account_id   = "egm-mini-etl-tasks"
  display_name = "EGM Mini ETL Cloud Tasks Invoker SA"
}

resource "google_cloud_run_v2_service_iam_member" "tasks_invoker" {
  name     = google_cloud_run_v2_service.api.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.tasks_invoker.email}"
}

resource "google_project_iam_member" "runtime_roles" {
  for_each = toset(["roles/cloudtasks.enqueuer", "roles/datastore.user"])

  project = var.project_id
  role    = each.key
  member  = "serviceAccount:${google_service_account.etl_runtime.email}"
}

# Il runtime crea task che agiscono come tasks_invoker.
resource "google_service_account_iam_member" "runtime_acts_as_tasks_invoker" {
  service_account_id = google_service_account.tasks_invoker.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.etl_runtime.email}"
}

# --- Account di deploy della pipeline (#7) ---
# Pool e provider WIF e gli account di Terraform li crea il bootstrap (tools/bootstrap/):
# sono le credenziali con cui la pipeline lancia Terraform, quindi Terraform non li tocca.

data "google_project" "this" {}

# Creato a mano il 2026-12-07 e adottato con un blocco import il 2026-12-10 (#7).
resource "google_service_account" "deploy" {
  account_id   = "egm-mini-etl-deploy"
  display_name = "EGM Mini ETL GitHub Deploy SA"
}

# Solo dal ref dell'ambiente (test: main). Authoritative sul ruolo: toglie l'accesso da altri ref.
resource "google_service_account_iam_binding" "deploy_wif" {
  service_account_id = google_service_account.deploy.name
  role               = "roles/iam.workloadIdentityUser"
  members = [
    "principalSet://iam.googleapis.com/projects/${data.google_project.this.number}/locations/global/workloadIdentityPools/${var.wif_pool_id}/attribute.ref/${var.deploy_ref}",
  ]
}

# Per la prova finale del rilascio (tools/smoke_test.py): può chiamare solo questo servizio (#10).
resource "google_cloud_run_v2_service_iam_member" "deploy_invoker" {
  name     = google_cloud_run_v2_service.api.name
  location = google_cloud_run_v2_service.api.location
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.deploy.email}"
}

resource "google_cloud_run_v2_service_iam_member" "deploy_developer" {
  name     = google_cloud_run_v2_service.api.name
  location = google_cloud_run_v2_service.api.location
  role     = "roles/run.developer"
  member   = "serviceAccount:${google_service_account.deploy.email}"
}

# gcloud run deploy legge lo stato dell'operazione (run.operations.get), che esiste solo a livello
# di progetto. run.viewer è sola lettura su Cloud Run: scelta della persona su #7.
resource "google_project_iam_member" "deploy_run_viewer" {
  project = var.project_id
  role    = "roles/run.viewer"
  member  = "serviceAccount:${google_service_account.deploy.email}"
}

resource "google_artifact_registry_repository_iam_member" "deploy_writer" {
  repository = google_artifact_registry_repository.repo.name
  location   = google_artifact_registry_repository.repo.location
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${google_service_account.deploy.email}"
}

resource "google_service_account_iam_member" "deploy_acts_as_runtime" {
  service_account_id = google_service_account.etl_runtime.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.deploy.email}"
}
