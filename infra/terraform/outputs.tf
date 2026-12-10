output "artifact_registry_repo" {
  value = "${var.region}-docker.pkg.dev/${var.project_id}/${var.repo_name}"
}

output "cloud_run_url" {
  value = google_cloud_run_v2_service.api.uri
}

output "scheduler_job_name" {
  value = google_cloud_scheduler_job.ingest_job.name
}

output "dashboard_url" {
  description = "Dashboard EGM Mini ETL in Cloud Monitoring"
  value       = "https://console.cloud.google.com/monitoring/dashboards/builder/${basename(google_monitoring_dashboard.etl.id)}?project=${var.project_id}"
}
