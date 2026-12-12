# Modelli Gemini e cache delle loro risposte, per il crawler (#60).
# Flash passa da Vertex AI con l'account di runtime: nessuna chiave.
# Decision non è ancora su Vertex AI: usa una chiave della Gemini API, nella cassaforte qui sotto (#64).

locals {
  # Gli stessi nomi del .env in locale (docs/sviluppo.md). I primi tre li legge la libreria google-genai.
  env_modelli = {
    GOOGLE_CLOUD_PROJECT      = var.project_id
    GOOGLE_CLOUD_LOCATION     = "eu" # elaborazione in Europa; in europe-west1 Flash non c'è
    GOOGLE_GENAI_USE_VERTEXAI = "true"
    FIRESTORE_DATABASE        = google_firestore_database.crawler.name
  }
}

# A parte dal registro delle run, che sta in (default): la cache si può svuotare senza rischi.
resource "google_firestore_database" "crawler" {
  name                    = "crawler"
  location_id             = var.region # non modificabile dopo la creazione
  type                    = "FIRESTORE_NATIVE"
  delete_protection_state = "DELETE_PROTECTION_ENABLED"

  depends_on = [google_project_service.apis]
}

# La chiave la crea la persona in console, legata a questo account e limitata alla Gemini API: fuori da
# Terraform, perché il valore finirebbe nello stato. Account senza ruoli: chi trovasse la chiave non ha altro.
resource "google_service_account" "gemini_decision" {
  account_id   = "gemini-decision-test"
  display_name = "gemini-decision-test"
  description  = "Solo per la chiave di Gemini Decision (#64), nessun ruolo"
}

import {
  to = google_service_account.gemini_decision
  id = "projects/${var.project_id}/serviceAccounts/gemini-decision-test@${var.project_id}.iam.gserviceaccount.com"
}

# Cassaforte: il valore lo carica la persona (docs/sviluppo.md).
resource "google_secret_manager_secret" "gemini_api_key" {
  secret_id = "gemini-api-key"

  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }

  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_iam_member" "runtime_reads_gemini_api_key" {
  secret_id = google_secret_manager_secret.gemini_api_key.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.etl_runtime.email}"
}
