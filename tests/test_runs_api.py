from datetime import UTC, datetime
from importlib.metadata import version

import pytest
from fastapi.testclient import TestClient

import etl.api
from etl.adapters.database_memory import DatabaseMemory
from etl.adapters.ledger_memory import RunLedgerMemory
from etl.adapters.taskqueue_memory import InMemoryTaskQueue
from etl.api import app
from etl.runs.facade import TaskFacade
from etl.runs.models import RunStatus
from etl.runs.service import RunService

SCHEDULE_HEADER = {"X-CloudScheduler-ScheduleTime": "2026-12-09T10:15:00Z"}
RUN_KEY = "main@2026-12-09T10:15:00+00:00"
NOW = datetime(2026, 12, 9, 10, 15, 5, tzinfo=UTC)


@pytest.fixture(autouse=True)
def files_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(etl.api.settings, "files_dir", str(tmp_path))


def wire(inline: bool) -> tuple[RunLedgerMemory, InMemoryTaskQueue, DatabaseMemory]:
    ledger, database = RunLedgerMemory(), DatabaseMemory()
    queue = InMemoryTaskQueue()
    service = RunService(
        ledger, queue, TaskFacade(etl.api.settings.files_dir, database), clock=lambda: NOW
    )
    if inline:
        queue.handler = service.execute
    app.state.run_service = service
    return ledger, queue, database


def test_scheduler_launch_runs_inline_to_completed():
    # AC6: senza GCP, coda inline
    ledger, _, database = wire(inline=True)
    resp = TestClient(app).post("/runs", json={"flow": "main"}, headers=SCHEDULE_HEADER)
    assert resp.status_code == 202
    assert resp.json()["run_key"] == RUN_KEY
    assert ledger.get(RUN_KEY).status == RunStatus.COMPLETED
    assert len(database.announcements) == 3  # 3 ticker di default: 4 item grezzi, 1 duplicato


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


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def wire_with_clock(now: datetime) -> tuple[RunLedgerMemory, InMemoryTaskQueue, Clock]:
    ledger, queue, clock = RunLedgerMemory(), InMemoryTaskQueue(), Clock(now)
    app.state.run_service = RunService(
        ledger, queue, TaskFacade(etl.api.settings.files_dir, DatabaseMemory()), clock=clock
    )
    return ledger, queue, clock


def test_manual_scheduler_launch_does_not_take_next_slot():
    # #28 AC1: "Forza esecuzione" alle 10:16:30 manda l'orario del prossimo slot (10:30)
    _, queue, clock = wire_with_clock(datetime(2026, 12, 9, 10, 16, 30, tzinfo=UTC))
    client = TestClient(app)
    next_slot = {"X-CloudScheduler-ScheduleTime": "2026-12-09T10:30:00Z"}
    manual = client.post("/runs", json={"flow": "main"}, headers=next_slot).json()
    assert manual["run_key"] == "main@2026-12-09T10:16:00+00:00" and manual["enqueued"]

    clock.now = datetime(2026, 12, 9, 10, 30, 1, 400000, tzinfo=UTC)
    scheduled = client.post(
        "/runs",
        json={"flow": "main"},
        headers={"X-CloudScheduler-ScheduleTime": "2026-12-09T10:30:01Z"},
    ).json()
    assert scheduled["run_key"] == "main@2026-12-09T10:30:00+00:00" and scheduled["enqueued"]
    assert len(queue.tasks) == 2


def test_scheduler_delay_seconds_are_not_in_run_key():
    # #28 AC2
    wire_with_clock(NOW)
    header = {"X-CloudScheduler-ScheduleTime": "2026-12-09T10:15:01.700Z"}
    resp = TestClient(app).post("/runs", json={"flow": "main"}, headers=header)
    assert resp.json()["run_key"] == RUN_KEY


def test_scheduler_retry_on_same_slot_is_duplicate():
    # #28 AC3: lo Scheduler ritenta con lo stesso header
    _, queue, clock = wire_with_clock(NOW)
    client = TestClient(app)
    header = {"X-CloudScheduler-ScheduleTime": "2026-12-09T10:15:01Z"}
    assert client.post("/runs", json={"flow": "main"}, headers=header).json()["enqueued"]
    clock.now = NOW.replace(minute=17)
    assert not client.post("/runs", json={"flow": "main"}, headers=header).json()["enqueued"]
    assert len(queue.tasks) == 1


def test_trace_header_ends_up_on_every_request_line(json_logs, monkeypatch):
    # #20 AC3
    monkeypatch.setattr(etl.api.settings, "gcp_project_id", "prj")
    wire(inline=True)
    header = {**SCHEDULE_HEADER, "X-Cloud-Trace-Context": "105445aa7843bc8bf206b12000100000/1;o=1"}
    TestClient(app).post("/runs", json={"flow": "main"}, headers=header)
    run_lines = [line for line in json_logs.lines if line.get("event", "").startswith("run.")]
    assert {line["event"] for line in run_lines} >= {"run.queued", "run.started", "run.completed"}
    expected = "projects/prj/traces/105445aa7843bc8bf206b12000100000"
    assert all(line["logging.googleapis.com/trace"] == expected for line in run_lines)


def test_health_checks_that_the_file_archive_is_writable(monkeypatch, tmp_path):
    # #45
    client = TestClient(app)
    monkeypatch.setattr(etl.api.settings, "files_dir", str(tmp_path / "files"))
    risposta = client.get("/health")
    assert risposta.status_code == 200
    assert risposta.json()["collettore"] == version("bynca-collettore")  # ADR 0009

    (tmp_path / "occupato").write_text("un file, non una cartella")
    monkeypatch.setattr(etl.api.settings, "files_dir", str(tmp_path / "occupato"))
    assert client.get("/health").status_code == 503


def test_unknown_flow_is_rejected():
    wire(inline=True)
    body = {"flow": "inesistente", "slot": "2026-12-09T10:00:00Z"}
    assert TestClient(app).post("/runs", json=body).status_code == 422
