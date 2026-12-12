# Copia giornaliera dei database Firestore, tenuta 7 giorni (#66, ADR 0005 punto 8).
# L'ora della copia la sceglie Google. Il ripristino va sempre in un database nuovo: docs/runbook.md.
resource "google_firestore_backup_schedule" "giornaliera" {
  for_each = {
    default = google_firestore_database.default.name
    crawler = google_firestore_database.crawler.name
  }

  database  = each.value
  retention = "604800s" # 7 giorni

  daily_recurrence {}
}
