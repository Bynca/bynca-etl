from fastapi.testclient import TestClient

from etl.adapters.queue_memory import InMemoryQueue
from etl.adapters.store_sqlite import StoreSQLite
from etl.api import app
from etl.contracts import JobStatus
from etl.workers.run_extract import process_one_extract
from etl.workers.run_load import process_one_load
from etl.workers.run_transform import process_one_transform


def test_end_to_end_ingest_extract_transform_load_and_retry():
    queue = InMemoryQueue()
    store = StoreSQLite(":memory:")
    app.state.queue = queue
    app.state.store = store

    client = TestClient(app)
    resp = client.post(
        "/jobs",
        json={
            "perimeter": "egm-test",
            "tickers": ["EGM1", "EGM2"],
            "simulate_transient_error": True,
        },
    )
    assert resp.status_code == 202
    job_id = resp.json()["job_id"]

    # Primo tentativo fallisce con errore transitorio -> viene rimesso in coda con attempt=2
    assert process_one_extract(queue, store, max_retries=3) is True
    # Secondo tentativo riesce -> pubblica su transform
    assert process_one_extract(queue, store, max_retries=3) is True
    # Transform deduplica il duplicato su EGM1 -> 2 record unici su 3 raw items
    assert process_one_transform(queue, store) is True
    # Load salva su SQLite
    assert process_one_load(queue, store) is True

    job = store.get_job(job_id)
    assert job is not None
    assert job["status"] == JobStatus.COMPLETED.value
    assert store.count_records() == 2
