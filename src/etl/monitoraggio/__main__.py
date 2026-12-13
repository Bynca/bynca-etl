"""Avvio del job: `python -m etl.monitoraggio`. Esce con 1 se una fonte non è stata copiata."""

import logging
import sys

import psycopg

from etl.config import get_settings
from etl.logging import configure_logging
from etl.monitoraggio.copia import giro
from etl.monitoraggio.destinazione import DestinazionePostgres
from etl.monitoraggio.gcp import FontiGcp


def main() -> int:
    s = get_settings()
    configure_logging(s.log_level)
    url = s.monitoraggio_database_url.get_secret_value()
    if not url:
        logging.getLogger(__name__).error(
            "Manca MONITORAGGIO_DATABASE_URL", extra={"event": "monitoraggio.giro"}
        )
        return 1
    fonti = FontiGcp(
        project=s.gcp_project_id,
        cronistoria=s.monitoraggio_cronistoria,
        flussi=s.monitoraggio_flussi,
        costi=s.monitoraggio_costi,
        misure=s.monitoraggio_misure,
        runbook=s.monitoraggio_runbook,
    )
    with psycopg.connect(url, autocommit=True, connect_timeout=10) as conn:
        fallite = giro(fonti, DestinazionePostgres(conn))
    return 1 if fallite else 0


if __name__ == "__main__":
    sys.exit(main())
