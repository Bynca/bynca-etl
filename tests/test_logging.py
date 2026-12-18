import json
import logging
import sys

import pytest

from etl.logging import JsonFormatter, log_context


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
        "stage": "extract",
        "attempt": 2,
        "duration_ms": 12,
        "error": "x",
        "records_count": 3,
    }
    payload = _format(_record(logging.INFO, **extra))
    for key, value in extra.items():
        assert payload[key] == value
    assert payload["logger"] == "etl.test"
    assert payload["message"] == "msg"


def test_contesto_di_run_su_ogni_riga_solo_dentro_il_contesto() -> None:
    # #20 AC1
    from etl.logging import log_context

    with log_context(run_key="main@x", correlation_id="c1", flow="main"):
        inside = _format(_record(logging.INFO, stage="load"))
    outside = _format(_record(logging.INFO))
    assert inside["run_key"] == "main@x" and inside["correlation_id"] == "c1"
    assert inside["stage"] == "load"
    assert "run_key" not in outside and "correlation_id" not in outside


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (
            "105445aa7843bc8bf206b12000100000/1;o=1",
            "projects/prj/traces/105445aa7843bc8bf206b12000100000",
        ),
        ("abc123", "projects/prj/traces/abc123"),
        ("non-esadecimale/1", None),
        (None, None),
    ],
)
def test_trace_field(header, expected) -> None:
    from etl.logging import trace_field

    assert trace_field(header, "prj") == expected
    assert trace_field(header, "") is None


def test_gli_eventi_run_dicono_origine_e_comando_dal_contesto() -> None:
    with log_context(run_key="prezzi@x", flow="prezzi"):
        evento = _format(_record(logging.INFO, event="run.completed"))
        altro = _format(_record(logging.INFO, stage="load"))
    assert (evento["origine"], evento["comando"]) == ("etl", "prezzi")
    assert "origine" not in altro and "comando" not in altro


def test_origine_e_comando_espliciti_non_si_sovrascrivono() -> None:
    payload = _format(
        _record(logging.INFO, event="run.failed", flow="x", origine="collettore", comando="scarica")
    )
    assert (payload["origine"], payload["comando"]) == ("collettore", "scarica")
