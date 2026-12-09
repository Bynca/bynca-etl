from datetime import UTC, datetime

from fastapi.testclient import TestClient

from etl.adapters.ledger_memory import RunLedgerMemory
from etl.adapters.store_sqlite import StoreSQLite
from etl.adapters.taskqueue_memory import InMemoryTaskQueue
from etl.api import app
from etl.runs.facade import TaskFacade
from etl.runs.models import RunStatus
from etl.runs.service import RunService

SCHEDULE_HEADER = {"X-CloudScheduler-ScheduleTime": "2026-12-09T10:15:00Z"}
RUN_KEY = "main@2026-12-09T10:15:00+00:00"
NOW = datetime(2026, 12, 9, 10, 15, 5, tzinfo=UTC)


def wire(inline: bool) -> tuple[RunLedgerMemory, InMemoryTaskQueue, StoreSQLite]:
    ledger, store = RunLedgerMemory(), StoreSQLite(":memory:")
    queue = InMemoryTaskQueue()
    service = RunService(ledger, queue, TaskFacade(store), clock=lambda: NOW)
    if inline:
        queue.handler = service.execute
    app.state.run_service = service
    return ledger, queue, store


def test_scheduler_launch_runs_inline_to_completed():
    # AC6: senza GCP, coda inline
    ledger, _, store = wire(inline=True)
    resp = TestClient(app).post("/runs", json={"flow": "main"}, headers=SCHEDULE_HEADER)
    assert resp.status_code == 202
    assert resp.json()["run_key"] == RUN_KEY
    assert ledger.get(RUN_KEY).status == RunStatus.COMPLETED
    assert store.count_records() == 3  # 3 ticker di default: 4 item grezzi, 1 duplicato


def test_task_endpoint_executes_queued_task():
    ledger, queue, _ = wire(inline=False)
    client = TestClient(app)
    client.post("/runs", json={"flow": "main"}, headers=SCHEDULE_HEADER)
    task = queue.tasks[0]
    resp = client.post("/tasks/main", json=task.model_dump(mode="json"))
    assert resp.status_code == 200 and resp.json()["outcome"] == "completed"
    again = client.post("/tasks/main", json=task.model_dump(mode="json"))
    assert again.status_code == 200 and again.json()["outcome"] == "duplicate"


def test_manual_launch_needs_a_slot():
    wire(inline=True)
    client = TestClient(app)
    assert client.post("/runs", json={"flow": "main"}).status_code == 422
    resp = client.post("/runs", json={"flow": "main", "slot": "2026-12-09T11:00:00+01:00"})
    assert resp.json()["run_key"] == "main@2026-12-09T10:00:00+00:00"


def test_failed_task_returns_500_so_cloud_tasks_retries():
    ledger, queue, _ = wire(inline=False)
    client = TestClient(app)
    client.post(
        "/runs",
        json={"flow": "main", "params": {"tickers": []}},
        headers=SCHEDULE_HEADER,
    )
    task = queue.tasks[0].model_dump(mode="json")
    task["params"] = {"tickers": "non-una-lista"}
    resp = client.post("/tasks/main", json=task)
    assert resp.status_code == 500
    assert ledger.get(RUN_KEY).status == RunStatus.FAILED


def test_unknown_task_type_is_404():
    _, queue, _ = wire(inline=False)
    client = TestClient(app)
    client.post("/runs", json={"flow": "main"}, headers=SCHEDULE_HEADER)
    body = queue.tasks[0].model_dump(mode="json")
    assert client.post("/tasks/sconosciuto", json=body).status_code == 404
