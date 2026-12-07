import sqlite3
from pathlib import Path

from etl.contracts import JobStatus, TransformedRecord


class StoreSQLite:
    """Storage SQLite con vincolo UNIQUE su dedup_key per garantire idempotenza."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    error TEXT
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS comunicati (
                    dedup_key TEXT PRIMARY KEY,
                    ticker TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    normalized_title TEXT NOT NULL,
                    is_price_sensitive INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    last_job_id TEXT NOT NULL
                )
                """
            )

    def create_job(self, job_id: str, status: JobStatus = JobStatus.QUEUED) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO jobs (job_id, status, error)
                VALUES (?, ?, NULL)
                ON CONFLICT(job_id) DO UPDATE SET status = excluded.status
                """,
                (job_id, status.value),
            )

    def update_job_status(self, job_id: str, status: JobStatus, error: str | None = None) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO jobs (job_id, status, error)
                VALUES (?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status = excluded.status,
                    error = COALESCE(excluded.error, jobs.error)
                """,
                (job_id, status.value, error),
            )

    def get_job(self, job_id: str) -> dict | None:
        cur = self._conn.execute(
            "SELECT job_id, status, error FROM jobs WHERE job_id = ?",
            (job_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None

    def upsert_records(self, job_id: str, records: list[TransformedRecord]) -> int:
        if not records:
            return 0
        rows = [
            (
                rec.dedup_key,
                rec.ticker,
                rec.published_at.isoformat(),
                rec.normalized_title,
                1 if rec.is_price_sensitive else 0,
                rec.source,
                job_id,
            )
            for rec in records
        ]
        with self._conn:
            self._conn.executemany(
                """
                INSERT INTO comunicati (
                    dedup_key, ticker, published_at, normalized_title,
                    is_price_sensitive, source, last_job_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(dedup_key) DO UPDATE SET
                    is_price_sensitive = excluded.is_price_sensitive,
                    source = excluded.source,
                    last_job_id = excluded.last_job_id
                """,
                rows,
            )
        return len(rows)

    def count_records(self) -> int:
        cur = self._conn.execute("SELECT COUNT(*) AS cnt FROM comunicati")
        row = cur.fetchone()
        return int(row["cnt"]) if row else 0
