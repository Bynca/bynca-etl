import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            # Cloud Logging legge il livello solo dal campo "severity".
            "severity": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in (
            "job_id",
            "stage",
            "attempt",
            "idempotency_key",
            "duration_ms",
            "error",
            "records_count",
            "event",
            "flow",
            "task_type",
            "run_key",
            "correlation_id",
            "forced",
            "reason",
        ):
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level_name: str = "INFO") -> None:
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(getattr(logging, level_name.upper(), logging.INFO))

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
