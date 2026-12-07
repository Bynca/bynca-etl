output "artifact_registry_repo" {
  value = "${var.region}-docker.pkg.dev/${var.project_id}/${var.repo_name}"
}

output "cloud_run_url" {
  value = google_cloud_run_v2_service.api.uri
}

output "scheduler_job_name" {
  value = google_cloud_scheduler_job.ingest_job.name
}
