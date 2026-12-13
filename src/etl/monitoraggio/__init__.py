"""Copia del monitoraggio delle run su un Supabase dedicato (ADR 0006, #84).

Un Cloud Run job a parte, lanciato ogni 10 minuti: legge da GCP e scrive sullo schema
`monitoraggio` (db/monitoraggio.sql). Le run non lo chiamano mai.
"""
