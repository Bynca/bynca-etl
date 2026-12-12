# Cronistoria delle run (#71): gli eventi run.* vanno anche in un bucket di log a parte, tenuto 10 anni,
# interrogabile in SQL da Log Analytics (dashboard e console) e da BigQuery (dataset collegato, solo identità dell'organizzazione). Firestore decide; qui si ricorda.
# Non si toglie dal _Default: la dashboard e gli alert continuano a leggere da lì.

resource "google_logging_project_bucket_config" "cronistoria" {
  project          = var.project_id
  location         = var.region
  bucket_id        = "cronistoria-run"
  description      = "Eventi run.* di ${var.service_name}: la storia di ogni run e tentativo (#71)"
  retention_days   = 3650 # il massimo consentito
  enable_analytics = true
  deletion_policy  = "PREVENT" # la storia non si cancella con un apply
}

resource "google_logging_project_sink" "cronistoria" {
  project     = var.project_id
  name        = "cronistoria-run"
  destination = "logging.googleapis.com/${google_logging_project_bucket_config.cronistoria.id}"
  filter      = "${local.run_logs} AND jsonPayload.event=~\"^run\\.\""
  # bucket nello stesso progetto: non serve dare permessi all'identità della sink
  unique_writer_identity = true
}

# Lo stesso bucket visto da BigQuery come dataset `cronistoria_run`, con la vista `_AllLogs`.
resource "google_logging_linked_dataset" "cronistoria" {
  link_id     = "cronistoria_run"
  bucket      = google_logging_project_bucket_config.cronistoria.id
  description = "Cronistoria delle run, in sola lettura (#71)"
  depends_on  = [google_project_service.apis]
}
