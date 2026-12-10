import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "smoke", Path(__file__).parents[1] / "tools/smoke_test.py"
)
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


def answers(*runs):
    """Un servizio finto: /health risponde, /runs dà una risposta per volta."""
    runs = [{"run_key": "main@x", "status": s, "enqueued": e} for s, e in runs]

    def call(path, body):
        if path == "/health":
            return {"status": "ok"}
        return runs.pop(0) if len(runs) > 1 else runs[0]

    return call


def test_passes_when_the_run_completes():
    call = answers(("queued", True), ("running", False), ("completed", False))
    assert smoke.smoke_test(call, "slot", pause=0) == "main@x"


@pytest.mark.parametrize(
    "runs",
    [
        [("queued", True), ("failed", False)],
        [("queued", True), ("queued", True)],  # era fallita, rimessa in coda
        [("skipped", False)],
        [("queued", True), ("running", False)],  # non finisce mai
    ],
)
def test_fails_when_the_run_does_not_complete(runs):
    with pytest.raises((RuntimeError, TimeoutError)):
        smoke.smoke_test(answers(*runs), "slot", attempts=3, pause=0)


def test_fails_when_the_service_does_not_answer():
    # #10 AC3
    with pytest.raises(OSError):
        smoke.smoke_test(smoke.http("http://127.0.0.1:9", ""), "slot")
