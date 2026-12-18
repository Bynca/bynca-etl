import logging
from datetime import UTC, datetime, timedelta

import pytest

from etl.adapters.ledger_memory import RunLedgerMemory
from etl.adapters.taskqueue_memory import InMemoryTaskQueue
from etl.runs.models import RunStatus, TaskPayload
from etl.runs.service import RunService

SLOT = datetime(2026, 12, 9, 10, 15, tzinfo=UTC)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class FakeFacade:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.fail_next = False

    def supports(self, tipo: str) -> bool:
        return tipo == "main"

    def campi_log(self, flow: str) -> dict[str, str]:
        return {"origine": "etl", "comando": flow}

    def run(self, tipo: str, run_key: str, correlation_id: str, params: dict) -> None:
        self.calls.append((tipo, run_key, correlation_id))
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("errore di business simulato")


@pytest.fixture
def env():
    clock = Clock(SLOT + timedelta(seconds=5))
    ledger = RunLedgerMemory()
    queue = InMemoryTaskQueue()
    facade = FakeFacade()
    service = RunService(ledger, queue, facade, clock=clock)
    return service, ledger, queue, facade, clock


def test_run_key_is_flow_plus_slot(env):
    service, *_ = env
    result = service.launch("main", SLOT)
    assert result.run_key == "main@2026-12-09T10:15:00+00:00"


def test_same_slot_twice_gives_one_run(env):
    # AC2
    service, ledger, queue, facade, _ = env
    first = service.launch("main", SLOT)
    second = service.launch("main", SLOT)
    assert first.enqueued and not second.enqueued
    assert len(queue.tasks) == 1
    assert service.execute(queue.tasks[0]).outcome == "completed"
    assert service.execute(queue.tasks[0]).outcome == "duplicate"
    assert len(facade.calls) == 1
    assert ledger.get(first.run_key).status == RunStatus.COMPLETED


def test_waiting_run_starts_later_or_is_skipped_after_max_wait(env):
    # AC3: la coda consegna un task alla volta; quello in attesa parte dopo, entro MAX_WAIT
    service, ledger, queue, _, clock = env
    service.launch("main", SLOT)
    service.launch("main", SLOT + timedelta(minutes=15))
    service.launch("main", SLOT + timedelta(minutes=30))
    first, second, third = queue.tasks

    clock.now = SLOT + timedelta(minutes=20)
    assert service.execute(first).outcome == "skipped"
    assert ledger.get(first.run_key).reason == "max_wait"

    assert service.execute(second).outcome == "completed"

    clock.now = SLOT + timedelta(minutes=46)
    assert service.execute(third).outcome == "skipped"


def test_force_reruns_completed_through_the_queue(env):
    # AC4
    service, ledger, queue, facade, _ = env
    service.launch("main", SLOT)
    service.execute(queue.tasks[0])

    assert not service.launch("main", SLOT).enqueued
    forced = service.launch("main", SLOT, force=True)
    assert forced.enqueued and len(queue.tasks) == 2
    assert queue.tasks[1].forced is True

    assert service.execute(queue.tasks[1]).outcome == "completed"
    record = ledger.get(forced.run_key)
    assert record.forced is True and record.attempts == 2
    assert len(facade.calls) == 2


def test_forced_run_waits_from_enqueue_not_from_slot(env):
    service, _, queue, _, clock = env
    service.launch("main", SLOT)
    service.execute(queue.tasks[0])
    clock.now = SLOT + timedelta(hours=3)
    service.launch("main", SLOT, force=True)
    clock.now += timedelta(minutes=1)
    assert service.execute(queue.tasks[1]).outcome == "completed"


def test_force_on_running_run_does_not_enqueue_twice(env):
    service, ledger, queue, _, clock = env
    launched = service.launch("main", SLOT)
    assert ledger.claim(launched.run_key, "altro-tentativo", clock(), timedelta(minutes=25))
    assert not service.launch("main", SLOT, force=True).enqueued
    assert len(queue.tasks) == 1


def test_valid_lock_means_duplicate_and_state_untouched(env):
    # AC5, prima parte
    service, ledger, queue, facade, clock = env
    launched = service.launch("main", SLOT)
    ledger.claim(launched.run_key, "tentativo-1", clock(), timedelta(minutes=25))
    before = ledger.get(launched.run_key)

    clock.now += timedelta(minutes=10)
    assert service.execute(queue.tasks[0]).outcome == "duplicate"
    assert ledger.get(launched.run_key) == before
    assert facade.calls == []


def test_expired_lock_is_taken_over(env):
    # AC5, seconda parte
    service, ledger, queue, facade, clock = env
    launched = service.launch("main", SLOT)
    ledger.claim(launched.run_key, "tentativo-1", clock(), timedelta(minutes=1))

    clock.now += timedelta(minutes=2)
    assert service.execute(queue.tasks[0]).outcome == "completed"
    record = ledger.get(launched.run_key)
    assert record.attempts == 2 and record.correlation_id != "tentativo-1"
    # il vecchio tentativo non può più chiudere la run
    assert not ledger.complete(launched.run_key, "tentativo-1", clock())


def test_failure_is_recorded_and_retry_completes(env):
    service, ledger, queue, facade, _ = env
    launched = service.launch("main", SLOT)
    facade.fail_next = True
    assert service.execute(queue.tasks[0]).outcome == "failed"
    record = ledger.get(launched.run_key)
    assert record.status == RunStatus.FAILED and "simulato" in record.error

    assert service.execute(queue.tasks[0]).outcome == "completed"
    assert ledger.get(launched.run_key).attempts == 2


def test_unknown_run_is_duplicate(env):
    service, *_ = env
    payload = TaskPayload(run_key="main@mai-registrata", flow="main")
    assert service.execute(payload).outcome == "duplicate"


def test_enqueue_failure_marks_run_failed(env):
    service, ledger, queue, _, _ = env

    def broken(payload, target_base_url=None):
        raise ConnectionError("Cloud Tasks non raggiungibile")

    queue.enqueue = broken
    with pytest.raises(ConnectionError):
        service.launch("main", SLOT)
    record = ledger.get("main@2026-12-09T10:15:00+00:00")
    assert record.status == RunStatus.FAILED
    # al lancio successivo dello Scheduler la run torna in coda
    queue.enqueue = InMemoryTaskQueue().enqueue
    assert service.launch("main", SLOT).enqueued


def test_lifecycle_events_have_their_fields_and_business_lines_carry_run_context(env, json_logs):
    # #20 AC1 e AC2
    service, *_ = env
    facade_logger = logging.getLogger("etl.test.business")
    service.facade.run = lambda *a: facade_logger.info("riga di business")
    launched = service.launch("main", SLOT)
    result = service.execute(env[2].tasks[0])

    queued = json_logs.events("run.queued")[0]
    assert queued["run_key"] == launched.run_key and queued["forced"] is False
    started = json_logs.events("run.started")[0]
    assert started["attempt"] == 1 and started["correlation_id"] == result.correlation_id
    completed = json_logs.events("run.completed")[0]
    assert "duration_ms" in completed and completed["severity"] == "INFO"

    business = next(line for line in json_logs.lines if line["message"] == "riga di business")
    assert business["run_key"] == launched.run_key
    assert business["correlation_id"] == result.correlation_id
    assert business["flow"] == "main" and business["task_type"] == "main"
    # fuori dalla run il contesto non resta attaccato
    logging.getLogger("etl.test").info("dopo")
    assert "run_key" not in json_logs.lines[-1]


def test_failed_event_is_error_with_stack_trace(env, json_logs):
    service, ledger, queue, facade, _ = env
    service.launch("main", SLOT)
    facade.fail_next = True
    service.execute(queue.tasks[0])
    failed = json_logs.events("run.failed")[0]
    assert failed["severity"] == "ERROR" and "simulato" in failed["error"]
    assert failed["error_type"] == "RuntimeError"
    assert failed["exception"].startswith("Traceback")


def test_duplicates_are_run_duplicate_with_reason_and_never_skipped(env, json_logs):
    # #20 AC2b
    service, ledger, queue, _, clock = env
    launched = service.launch("main", SLOT)
    service.launch("main", SLOT)  # already_registered

    ledger.claim(launched.run_key, "altro", clock(), timedelta(minutes=25))
    before = ledger.get(launched.run_key)
    service.execute(queue.tasks[0])  # running
    assert ledger.get(launched.run_key) == before

    ledger.complete(launched.run_key, "altro", clock())
    closed = ledger.get(launched.run_key)
    service.execute(queue.tasks[0])  # closed
    assert ledger.get(launched.run_key) == closed

    service.execute(TaskPayload(run_key="main@mai-registrata", flow="main"))  # unknown_run

    reasons = [(e["reason"], e["severity"]) for e in json_logs.events("run.duplicate")]
    assert reasons == [
        ("already_registered", "INFO"),
        ("running", "INFO"),
        ("closed", "INFO"),
        ("unknown_run", "WARNING"),
    ]
    assert json_logs.events("run.skipped") == []


def test_skipped_event_matches_ledger_status(env, json_logs):
    # #20 AC2b: ogni run.skipped corrisponde a una run skipped nel registro
    service, ledger, queue, _, clock = env
    launched = service.launch("main", SLOT)
    clock.now = SLOT + timedelta(minutes=20)
    service.execute(queue.tasks[0])
    skipped = json_logs.events("run.skipped")
    assert [(e["reason"], e["severity"]) for e in skipped] == [("max_wait", "WARNING")]
    assert ledger.get(launched.run_key).status == RunStatus.SKIPPED
