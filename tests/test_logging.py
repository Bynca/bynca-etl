import json
import logging
import sys

import pytest

from etl.logging import JsonFormatter


def _format(record: logging.LogRecord) -> dict:
    return json.loads(JsonFormatter().format(record))


def _record(level: int, msg: str = "msg", exc_info=None, **extra) -> logging.LogRecord:
    record = logging.LogRecord("etl.test", level, __file__, 1, msg, None, exc_info)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


@pytest.mark.parametrize(
    ("level", "expected"),
    [
        (logging.DEBUG, "DEBUG"),
        (logging.INFO, "INFO"),
        (logging.WARNING, "WARNING"),
        (logging.ERROR, "ERROR"),
        (logging.CRITICAL, "CRITICAL"),
    ],
)
def test_severity_segue_il_livello_python(level: int, expected: str) -> None:
    payload = _format(_record(level))
    assert payload["severity"] == expected
    assert "level" not in payload


def test_exception_ha_severity_error_e_stack_trace() -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        payload = _format(_record(logging.ERROR, "fallito", exc_info=sys.exc_info()))
    assert payload["severity"] == "ERROR"
    assert payload["exception"].startswith("Traceback (most recent call last):")
    assert "ValueError: boom" in payload["exception"]


def test_campi_extra_invariati() -> None:
    extra = {
        "job_id": "j1",
        "stage": "extract",
        "attempt": 2,
        "idempotency_key": "j1:extract",
        "duration_ms": 12,
        "error": "x",
        "records_count": 3,
    }
    payload = _format(_record(logging.INFO, **extra))
    for key, value in extra.items():
        assert payload[key] == value
    assert payload["logger"] == "etl.test"
    assert payload["message"] == "msg"
