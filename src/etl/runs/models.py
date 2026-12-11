from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class RunRecord(BaseModel):
    """Documento `runs/{run_key}` del registro delle run (ADR 0001)."""

    run_key: str
    flow: str
    slot: datetime
    status: RunStatus
    queued_at: datetime
    forced: bool = False
    chained: bool = False  # lanciata da un'altra run: non ha un orario da rispettare
    attempts: int = 0
    correlation_id: str | None = None
    lock_expires_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: float | None = None
    error: str | None = None
    reason: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class TaskPayload(BaseModel):
    """Corpo del task inviato da Cloud Tasks a `POST /tasks/{tipo}`."""

    run_key: str
    flow: str
    tipo: str = "main"
    forced: bool = False
    params: dict[str, Any] = Field(default_factory=dict)
