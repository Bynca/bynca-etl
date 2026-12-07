from datetime import date

from etl.contracts import JobStatus, TransformedRecord
from etl.domain.load import load_records_idempotent
from etl.ports import StorePort


class FakeIdempotentStore(StorePort):
    def __init__(self) -> None:
        self._by_key: dict[str, TransformedRecord] = {}
        self.jobs: dict[str, JobStatus] = {}

    def create_job(self, job_id: str, status: JobStatus = JobStatus.QUEUED) -> None:
        self.jobs[job_id] = status

    def update_job_status(self, job_id: str, status: JobStatus, error: str | None = None) -> None:
        self.jobs[job_id] = status

    def upsert_records(self, job_id: str, records: list[TransformedRecord]) -> int:
        for rec in records:
            self._by_key[rec.dedup_key] = rec
        return len(records)

    def count_records(self) -> int:
        return len(self._by_key)


def test_double_load_is_idempotent():
    store = FakeIdempotentStore()
    store.create_job("job-1")
    records = [
        TransformedRecord(
            dedup_key="key-1",
            ticker="EGM1",
            published_at=date(2026, 12, 4),
            normalized_title="comunicato test",
            is_price_sensitive=True,
            source="fixture",
        )
    ]

    load_records_idempotent(store, "job-1", records)
    load_records_idempotent(store, "job-1", records)

    assert store.count_records() == 1
