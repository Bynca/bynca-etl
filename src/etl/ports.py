from datetime import datetime, timedelta
from typing import Any, Protocol

from etl.contracts import Collected
from etl.runs.models import RunRecord, TaskPayload


class DatabasePort(Protocol):
    """Database dei dati di business. `save` è idempotente e restituisce le righe nuove."""

    def save(self, data: Collected) -> int: ...


class RunLedgerPort(Protocol):
    """Registro delle run con lucchetto (ADR 0001)."""

    def register(self, record: RunRecord, force: bool = False) -> bool: ...
    def claim(
        self, run_key: str, correlation_id: str, now: datetime, lock_ttl: timedelta
    ) -> RunRecord | None: ...
    def complete(self, run_key: str, correlation_id: str, now: datetime) -> bool: ...
    def fail(self, run_key: str, correlation_id: str | None, now: datetime, error: str) -> bool: ...
    def skip(self, run_key: str, now: datetime, reason: str) -> bool: ...
    def get(self, run_key: str) -> RunRecord | None: ...
    def unfinished(self) -> list[RunRecord]: ...  # in corso o fallite


class TaskQueuePort(Protocol):
    def enqueue(self, payload: TaskPayload, target_base_url: str | None = None) -> None: ...


class TaskFacadePort(Protocol):
    def supports(self, tipo: str) -> bool: ...
    def run(
        self, tipo: str, run_key: str, correlation_id: str, params: dict[str, Any]
    ) -> str | None: ...
    def campi_log(self, flow: str) -> dict[str, str]: ...
