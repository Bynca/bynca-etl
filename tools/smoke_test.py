"""Prova dopo il deploy (#10): il servizio risponde e una run vera finisce bene.

Uso (Python 3.11+): ID_TOKEN=<token> python3 tools/smoke_test.py <URL del servizio>
Solo libreria standard: gira sul runner di GitHub senza installare niente.
"""

import json
import os
import sys
import time
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime

Call = Callable[[str, dict | None], dict]


def http(base_url: str, token: str) -> Call:
    def call(path: str, body: dict | None = None) -> dict:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(base_url.rstrip("/") + path, data, headers)
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)

    return call


def smoke_test(call: Call, slot: str, attempts: int = 36, pause: float = 5) -> str:
    """Restituisce la run_key della run finita; errore in ogni altro caso."""
    call("/health", None)
    # Ripetere POST /runs sullo stesso slot non rilancia la run: ne restituisce lo stato.
    run = call("/runs", {"slot": slot})
    for _ in range(attempts):
        if run["status"] == "completed":
            return run["run_key"]
        if run["status"] in ("failed", "skipped"):
            raise RuntimeError(f"run {run['run_key']} finita male: {run['status']}")
        time.sleep(pause)
        run = call("/runs", {"slot": slot})
        if run["enqueued"]:  # era fallita: POST /runs rimette in coda solo una run fallita
            raise RuntimeError(f"run {run['run_key']} fallita")
    raise TimeoutError(f"run {run['run_key']} ancora {run['status']}")


if __name__ == "__main__":
    now = datetime.now(UTC).isoformat()
    print("Run completata:", smoke_test(http(sys.argv[1], os.environ.get("ID_TOKEN", "")), now))
