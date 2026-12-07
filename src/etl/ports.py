from typing import Protocol

from etl.contracts import JobStatus, TransformedRecord


class QueuePort(Protocol):
    def publish(self, topic: str, payload: dict, idempotency_key: str) -> None: ...
    def consume(self, topic: str, timeout_s: float = 0.1) -> tuple[str, dict] | None: ...


class StorePort(Protocol):
    def create_job(self, job_id: str, status: JobStatus = JobStatus.QUEUED) -> None: ...
    def update_job_status(
        self,
        job_id: str,
        status: JobStatus,
        error: str | None = None,
    ) -> None: ...
    def upsert_records(self, job_id: str, records: list[TransformedRecord]) -> int: ...
    def count_records(self) -> int: ...
