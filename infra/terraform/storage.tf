# Archivio permanente dei file del crawler (#45). Cloud Run lo vede come la cartella /mnt/files.
# Come organizzarla non è deciso qui: spetta al crawler (#22, #41).

resource "google_storage_bucket" "files" {
  name                        = "${var.project_id}-files"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  # un file sovrascritto o cancellato per errore si recupera
  versioning {
    enabled = true
  }

  lifecycle {
    prevent_destroy = true
  }
}

resource "google_storage_bucket_iam_member" "runtime_files" {
  bucket = google_storage_bucket.files.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.etl_runtime.email}"
}
