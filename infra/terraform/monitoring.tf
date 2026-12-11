# Alert via email sulle run (ADR 0004, #4). Ogni alert punta alla sua sottosezione del runbook.

locals {
  run_logs            = "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"${var.service_name}\""
  run_count_metric    = "logging.googleapis.com/user/${google_logging_metric.run_count.name}"
  run_duration_metric = "logging.googleapis.com/user/${google_logging_metric.run_duration.name}"
  notify              = [google_monitoring_notification_channel.email.id]
}

resource "google_monitoring_notification_channel" "email" {
  display_name = "EGM Mini ETL · email alert"
  type         = "email"
  labels = {
    email_address = var.alert_email
  }
}

# --- Metriche ricavate dai log (eventi di #20) ---

resource "google_logging_metric" "run_count" {
  name        = "etl/run_count"
  description = "Run per esito: solo gli eventi di esito, che corrispondono allo stato in Firestore"
  filter      = "${local.run_logs} AND jsonPayload.event=(\"run.completed\" OR \"run.failed\" OR \"run.skipped\")"

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    labels {
      key = "flow"
    }
    labels {
      key = "esito"
    }
  }
  label_extractors = {
    flow  = "EXTRACT(jsonPayload.flow)"
    esito = "REGEXP_EXTRACT(jsonPayload.event, \"run\\\\.(\\\\w+)\")"
  }
}

resource "google_logging_metric" "run_duration" {
  name            = "etl/run_duration"
  description     = "Durata delle run completate, in millisecondi"
  filter          = "${local.run_logs} AND jsonPayload.event=\"run.completed\""
  value_extractor = "EXTRACT(jsonPayload.duration_ms)"

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "DISTRIBUTION"
    unit        = "ms"
    labels {
      key = "flow"
    }
  }
  label_extractors = {
    flow = "EXTRACT(jsonPayload.flow)"
  }
  bucket_options {
    exponential_buckets {
      num_finite_buckets = 24
      growth_factor      = 2
      scale              = 10
    }
  }
}

resource "google_logging_metric" "scheduler_attempts" {
  name        = "etl/scheduler_attempts"
  description = "Tentativi dello Scheduler per codice HTTP della risposta"
  filter      = "resource.type=\"cloud_scheduler_job\" AND resource.labels.job_id=~\"^etl-\" AND jsonPayload.\"@type\"=\"type.googleapis.com/google.cloud.scheduler.logging.AttemptFinished\""

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    labels {
      key = "codice"
    }
  }
  label_extractors = {
    codice = "EXTRACT(httpRequest.status)"
  }
}

# --- Alert policy ---

resource "google_monitoring_alert_policy" "run_failed" {
  display_name          = "EGM Mini ETL · Run fallita"
  combiner              = "OR"
  severity              = "ERROR"
  notification_channels = local.notify

  conditions {
    display_name = "run.failed in 15 minuti"
    condition_threshold {
      filter          = "metric.type=\"${local.run_count_metric}\" AND resource.type=\"cloud_run_revision\" AND metric.label.esito=\"failed\""
      comparison      = "COMPARISON_GT"
      threshold_value = var.alert_thresholds.failed_runs_15m
      duration        = "0s"
      aggregations {
        alignment_period     = "900s"
        per_series_aligner   = "ALIGN_SUM"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }
  documentation {
    content   = "Una run è fallita. Runbook: ${var.runbook_url}#run-fallita"
    mime_type = "text/markdown"
  }
}

resource "google_monitoring_alert_policy" "runs_skipped" {
  display_name          = "EGM Mini ETL · Run saltate"
  combiner              = "OR"
  severity              = "WARNING"
  notification_channels = local.notify

  conditions {
    display_name = "run.skipped in un'ora"
    condition_threshold {
      filter          = "metric.type=\"${local.run_count_metric}\" AND resource.type=\"cloud_run_revision\" AND metric.label.esito=\"skipped\""
      comparison      = "COMPARISON_GT"
      threshold_value = var.alert_thresholds.skipped_runs_1h
      duration        = "0s"
      aggregations {
        alignment_period     = "3600s"
        per_series_aligner   = "ALIGN_SUM"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }
  documentation {
    content   = "Più run saltate per attesa oltre MAX_WAIT. Runbook: ${var.runbook_url}#run-saltate"
    mime_type = "text/markdown"
  }
}

resource "google_monitoring_alert_policy" "run_slow" {
  display_name          = "EGM Mini ETL · Run lenta"
  combiner              = "OR"
  severity              = "WARNING"
  notification_channels = local.notify

  conditions {
    display_name = "durata p95 su un'ora"
    condition_threshold {
      filter          = "metric.type=\"${local.run_duration_metric}\" AND resource.type=\"cloud_run_revision\""
      comparison      = "COMPARISON_GT"
      threshold_value = var.alert_thresholds.p95_duration_ms
      duration        = "0s"
      aggregations {
        alignment_period   = "3600s"
        per_series_aligner = "ALIGN_PERCENTILE_95"
      }
    }
  }
  documentation {
    content   = "Le run si avvicinano al limite di 20 minuti. Runbook: ${var.runbook_url}#run-lenta"
    mime_type = "text/markdown"
  }
}

resource "google_monitoring_alert_policy" "no_success" {
  display_name          = "EGM Mini ETL · Nessuna run riuscita"
  combiner              = "OR"
  severity              = "ERROR"
  notification_channels = local.notify

  conditions {
    display_name = "nessun run.completed"
    condition_absent {
      filter   = "metric.type=\"${local.run_count_metric}\" AND resource.type=\"cloud_run_revision\" AND metric.label.esito=\"completed\""
      duration = "${var.alert_thresholds.no_success_s}s"
      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_SUM"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }
  documentation {
    content   = "Nessuna run è riuscita di recente: Scheduler fermo, servizio rotto o permessi persi. Runbook: ${var.runbook_url}#nessuna-run-riuscita"
    mime_type = "text/markdown"
  }
}

resource "google_monitoring_alert_policy" "queue_growing" {
  display_name          = "EGM Mini ETL · Coda che cresce"
  combiner              = "OR"
  severity              = "WARNING"
  notification_channels = local.notify

  conditions {
    display_name = "task in coda"
    condition_threshold {
      filter          = "metric.type=\"cloudtasks.googleapis.com/queue/depth\" AND resource.type=\"cloud_tasks_queue\" AND resource.label.queue_id=starts_with(\"etl-\")"
      comparison      = "COMPARISON_GT"
      threshold_value = var.alert_thresholds.queue_depth
      duration        = "${var.alert_thresholds.queue_depth_for_s}s"
      aggregations {
        alignment_period   = "300s"
        per_series_aligner = "ALIGN_MEAN"
      }
    }
  }
  documentation {
    content   = "I task si accumulano nella coda. Runbook: ${var.runbook_url}#coda-che-cresce"
    mime_type = "text/markdown"
  }
}

resource "google_monitoring_alert_policy" "http_5xx" {
  display_name          = "EGM Mini ETL · Errori del servizio"
  combiner              = "OR"
  severity              = "ERROR"
  notification_channels = local.notify

  conditions {
    display_name = "risposte 5xx in 15 minuti"
    condition_threshold {
      filter          = "metric.type=\"run.googleapis.com/request_count\" AND resource.type=\"cloud_run_revision\" AND resource.label.service_name=\"${var.service_name}\" AND metric.label.response_code_class=\"5xx\""
      comparison      = "COMPARISON_GT"
      threshold_value = var.alert_thresholds.http_5xx_15m
      duration        = "0s"
      aggregations {
        alignment_period     = "900s"
        per_series_aligner   = "ALIGN_SUM"
        cross_series_reducer = "REDUCE_SUM"
      }
    }
  }
  documentation {
    content   = "Il servizio risponde con errori 5xx. Una run fallita risponde 500 a Cloud Tasks: se è arrivato anche \"Run fallita\", parti da quello. Runbook: ${var.runbook_url}#errori-del-servizio"
    mime_type = "text/markdown"
  }
}

resource "google_monitoring_alert_policy" "scheduler_failed" {
  display_name          = "EGM Mini ETL · Scheduler"
  combiner              = "OR"
  severity              = "ERROR"
  notification_channels = local.notify

  conditions {
    display_name = "tentativo dello Scheduler fallito"
    condition_matched_log {
      filter = "resource.type=\"cloud_scheduler_job\" AND resource.labels.job_id=~\"^etl-\" AND severity>=ERROR"
    }
  }
  # obbligatorio per gli alert sui log: al massimo un'email ogni ora
  alert_strategy {
    notification_rate_limit {
      period = "3600s"
    }
    auto_close = "86400s"
  }
  documentation {
    content   = "Lo Scheduler non riesce a chiamare POST /runs. Runbook: ${var.runbook_url}#scheduler"
    mime_type = "text/markdown"
  }
}

# --- Dashboard (ADR 0004, #5) ---
# Il JSON è nel formato della console: si può modificare lì, esportare e incollare nel file.
# Va scritto come lo restituisce l'API (niente xPos/yPos a 0, `style: {}` nei testi),
# altrimenti ogni plan mostra una modifica: dopo ogni cambio, `terraform plan` deve dire "No changes".

locals {
  log_view         = "${var.project_id}.global._Default._AllLogs" # tabelle SQL, Log Analytics
  cronistoria_view = "${var.project_id}.${var.region}.${google_logging_project_bucket_config.cronistoria.bucket_id}._AllLogs"

  # i flussi dell'orario, più la prova che parte a ogni rilascio
  flussi_in_dashboard = concat(
    [for nome, f in local.flussi : { nome = nome, quando = f.quando }],
    [{ nome = "main", quando = "a ogni rilascio (prova)" }],
  )
}

resource "google_monitoring_dashboard" "etl" {
  depends_on = [google_logging_project_bucket_config.default, google_logging_project_bucket_config.cronistoria]

  dashboard_json = templatefile("${path.module}/dashboard.json.tftpl", {
    service     = var.service_name
    runbook_url = var.runbook_url
    nomi_flussi = jsonencode(local.flussi_in_dashboard[*].nome)
    scheduler   = "logging.googleapis.com/user/${google_logging_metric.scheduler_attempts.name}"
    # In PromQL la metrica dai log "etl/x" si chiama logging_googleapis_com:user_etl_x.
    prom_runs       = "logging_googleapis_com:user_${replace(google_logging_metric.run_count.name, "/", "_")}"
    prom_duration   = "logging_googleapis_com:user_${replace(google_logging_metric.run_duration.name, "/", "_")}"
    log_view        = local.log_view
    problemi_sql    = jsonencode(chomp(templatefile("${path.module}/sql/problemi.sql.tftpl", { log_view = local.log_view })))
    flussi_sql      = jsonencode(chomp(templatefile("${path.module}/sql/flussi.sql.tftpl", { log_view = local.log_view, flussi = local.flussi_in_dashboard })))
    cronistoria_sql = jsonencode(chomp(templatefile("${path.module}/sql/cronistoria.sql.tftpl", { log_view = local.cronistoria_view })))
  })
}

# Log Analytics sul bucket dei log, per le tabelle "una riga per run" della dashboard (#5).
# Gratis; una volta attivato non si può più spegnere (scelta della persona su #5).
resource "google_logging_project_bucket_config" "default" {
  project          = var.project_id
  location         = "global"
  bucket_id        = "_Default"
  retention_days   = 30
  enable_analytics = true
}
