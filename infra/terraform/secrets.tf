# Secret dell'app (#13). Qui ci sono solo le cassaforti, vuote: il valore lo carica la persona
# (docs/sviluppo.md), così non passa mai dal repository né dallo stato di Terraform.

resource "google_secret_manager_secret" "crawl4ai_api_key" {
  secret_id = "crawl4ai-api-key"

  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }

  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_iam_member" "runtime_reads_crawl4ai_api_key" {
  secret_id = google_secret_manager_secret.crawl4ai_api_key.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.etl_runtime.email}"
}

# Indirizzo del database, password compresa (#53).
resource "google_secret_manager_secret" "database_url" {
  secret_id = "database-url"

  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }

  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_iam_member" "runtime_reads_database_url" {
  secret_id = google_secret_manager_secret.database_url.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.etl_runtime.email}"
}
