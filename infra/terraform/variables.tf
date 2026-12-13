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

variable "alert_email" {
  type        = string
  sensitive   = true
  description = "Indirizzo degli alert. Mai nei file versionati: arriva da TF_VAR_alert_email (.env in locale, secret ALERT_EMAIL nella pipeline)"

  # senza il secret la pipeline passerebbe una stringa vuota e cancellerebbe l'indirizzo
  validation {
    condition     = strcontains(var.alert_email, "@")
    error_message = "Manca l'indirizzo degli alert: imposta TF_VAR_alert_email (in locale) o il secret ALERT_EMAIL (su GitHub)."
  }
}

variable "runbook_url" {
  type        = string
  default     = "https://github.com/Bynca/bynca-etl/blob/main/docs/runbook.md"
  description = "Pagina del runbook: ogni alert punta alla sua sezione"
}

variable "alert_thresholds" {
  type = object({
    failed_runs_15m   = number # run.failed in 15 minuti, oltre cui scatta
    skipped_runs_1h   = number # run.skipped in un'ora, oltre cui scatta
    p95_duration_ms   = number # durata p95 in un'ora
    no_success_s      = number # secondi senza run.completed
    queue_depth       = number # task in coda
    queue_depth_for_s = number # per quanto tempo
    http_5xx_15m      = number # risposte 5xx in 15 minuti, oltre cui scatta
  })
  default = {
    failed_runs_15m   = 0
    skipped_runs_1h   = 2
    p95_duration_ms   = 900000
    no_success_s      = 3600
    queue_depth       = 2
    queue_depth_for_s = 1800
    http_5xx_15m      = 0
  }
  description = "Soglie degli alert (ADR 0004): regolabili per ambiente"
}

variable "wif_pool_id" {
  type        = string
  default     = "github-actions-pool"
  description = "Pool WIF creato dal bootstrap"
}

variable "deploy_ref" {
  type        = string
  default     = "refs/heads/main"
  description = "Unico ref Git che può usare l'account di deploy (test: main; prod: i tag)"
}

variable "monitoraggio_attivo" {
  type        = bool
  default     = false
  description = "Copia del monitoraggio su Supabase (ADR 0006): true solo dopo aver caricato il secret monitoraggio-database-url"
}
