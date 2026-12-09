variable "project_id" {
  type        = string
  description = "ID del progetto GCP"
}

variable "region" {
  type        = string
  default     = "europe-west1"
  description = "Regione GCP di tutte le risorse (europe-west1, Belgio: Cloud Tasks non è disponibile a Milano)"
}

variable "repo_name" {
  type        = string
  default     = "egm-mini-etl"
  description = "Nome del repository Artifact Registry"
}

variable "service_name" {
  type        = string
  default     = "egm-mini-etl-api"
  description = "Nome del servizio Cloud Run"
}

variable "image_url" {
  type        = string
  description = "URI completo immagine Docker su Artifact Registry"
}

variable "schedule_cron" {
  type        = string
  default     = "*/15 * * * *"
  description = "Espressione cron per Cloud Scheduler"
}
