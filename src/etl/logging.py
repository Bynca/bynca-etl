import json
import logging
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

TRACE_FIELD = "logging.googleapis.com/trace"
_TRACE_ID = re.compile(r"^[0-9a-fA-F]{1,32}$")

# Campi che ogni riga riporta senza passarli a mano: run in corso e trace (ADR 0004).
_context: ContextVar[dict[str, Any] | None] = ContextVar("etl_log_context", default=None)


@contextmanager
def log_context(**fields: Any) -> Iterator[None]:
    token = _context.set(
        {**(_context.get() or {}), **{k: v for k, v in fields.items() if v is not None}}
    )
    try:
        yield
    finally:
        _context.reset(token)


def trace_field(header: str | None, project_id: str) -> str | None:
    """`X-Cloud-Trace-Context: TRACE_ID/SPAN_ID;o=1` → `projects/<id>/traces/<TRACE_ID>`."""
    if not header or not project_id:
        return None
    trace_id = header.split("/", 1)[0]
    # l'header arriva da fuori: solo esadecimale, niente altro finisce nei log
    return f"projects/{project_id}/traces/{trace_id}" if _TRACE_ID.match(trace_id) else None


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            # Cloud Logging legge il livello solo dal campo "severity".
            "severity": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **(_context.get() or {}),
        }
        for field in (
            "stage",
            "attempt",
            "duration_ms",
            "error",
            "error_type",
            "records_count",
            "event",
            "flow",
            "task_type",
            "run_key",
            "correlation_id",
            "forced",
            "reason",
            "origine",
            "comando",
            "versione_collettore",
        ):
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if str(payload.get("event", "")).startswith("run."):
            # per il curator (ADR 0008): da dove viene l'evento e quale comando girava (#95)
            payload.setdefault("origine", "etl")
            if "flow" in payload:
                payload.setdefault("comando", payload["flow"])
            if payload["origine"] != "collettore":
                # un caricamento lanciato dentro una raccolta non eredita la versione (ADR 0009)
                payload.pop("versione_collettore", None)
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
