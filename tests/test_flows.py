"""Più flussi nello stesso programma, e recupero automatico (#57)."""

from datetime import UTC, datetime, timedelta

import pytest

from etl.adapters.database_memory import DatabaseMemory
from etl.adapters.ledger_memory import RunLedgerMemory
from etl.adapters.taskqueue_memory import InMemoryTaskQueue
from etl.contracts import Collected, Company
from etl.runs.facade import TaskFacade
from etl.runs.models import RunStatus
from etl.runs.service import MAX_ATTEMPTS, RunService

SLOT = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
AT = "@2026-12-11T10:00:00+00:00"


class World:
    def __init__(self, tmp_path) -> None:
        self.now = SLOT + timedelta(seconds=5)
        self.ledger, self.queue, self.db = RunLedgerMemory(), InMemoryTaskQueue(), DatabaseMemory()
        facade = TaskFacade(tmp_path, self.db, flows=["prezzi", "comunicati", "giornaliero"])
        self.service = RunService(self.ledger, self.queue, facade, clock=lambda: self.now)

    def launch(self, flow, slot=SLOT, **params):
        self.service.launch(flow, slot, params=params)

    def deliver(self):
        """Cloud Tasks consegna il primo task in coda."""
        task = self.queue.tasks.pop(0)
        return f"{task.flow} {self.service.execute(task).outcome}"

    def deliver_all(self):
        return [self.deliver() for _ in iter(lambda: bool(self.queue.tasks), False)]

    def status(self, flow):
        return self.ledger.get(flow + AT).status


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_two_flows_at_the_same_time_do_not_mix(world):
    # AC2
    world.launch("prezzi", argomenti=["prezzi"])
    world.launch("comunicati", argomenti=["comunicati"])
    assert sorted(world.deliver_all()) == [
        "comunicati completed",
        "comunicati-load completed",
        "prezzi completed",
        "prezzi-load completed",
    ]
    assert len(world.db.prices) == 3 and len(world.db.announcements) == 4
    assert set(world.db.prices.values()) == {"prezzi" + AT}
    assert set(world.db.announcements.values()) == {"comunicati" + AT}


def test_only_known_flows_exist(world):
    known = ["main", "main-load", "prezzi", "prezzi-load", "recupero"]
    assert all(world.service.supports(f) for f in known)
    assert not any(world.service.supports(f) for f in ["altro", "altro-load", "-load", ""])


def fail_the_load(world):
    world.launch("prezzi")
    world.deliver()
    save, world.db.save = world.db.save, _broken
    assert world.deliver() == "prezzi-load failed"
    world.db.save = save


def _broken(data):
    raise ConnectionError("database non raggiungibile")


def recover(world):
    world.launch("recupero", world.now)
    return world.deliver_all()


def test_recovery_relaunches_a_failed_load(world):
    # AC3, buco 1
    fail_the_load(world)
    world.now += timedelta(minutes=30)
    assert recover(world) == ["recupero completed", "prezzi-load completed"]
    assert len(world.db.prices) == 3


def test_recovery_leaves_time_to_the_normal_retries(world):
    fail_the_load(world)
    world.now += timedelta(minutes=5)
    assert recover(world) == ["recupero completed"]


def test_recovery_does_not_repeat_a_failed_collection(world):
    # AC3: raccogliere costa crediti
    world.launch("prezzi", tickers="non-una-lista")
    assert world.deliver() == "prezzi failed"
    world.now += timedelta(hours=1)
    assert recover(world) == ["recupero completed"]
    assert world.status("prezzi") == RunStatus.FAILED


def test_recovery_restarts_a_run_left_hanging(world, json_logs):
    # AC3, buco 2: il programma muore dopo aver preso il lucchetto
    world.launch("prezzi")
    task = world.queue.tasks.pop(0)
    world.ledger.claim("prezzi" + AT, "tentativo-morto", world.now, timedelta(minutes=25))
    world.now += timedelta(minutes=1)
    assert world.service.execute(task).outcome == "duplicate"  # il ritentativo rinuncia
    assert recover(world) == ["recupero completed"]  # lucchetto valido: potrebbe girare ancora

    world.now += timedelta(minutes=30)
    assert recover(world) == ["recupero completed", "prezzi completed", "prezzi-load completed"]
    interrupted = [e for e in json_logs.events("run.failed") if e["error_type"] == "Interrotta"]
    assert [e["run_key"] for e in interrupted] == ["prezzi" + AT]


def test_recovery_gives_up_after_too_many_attempts(world):
    fail_the_load(world)
    key = "prezzi-load" + AT
    world.ledger._docs[key] = world.ledger.get(key).model_copy(update={"attempts": MAX_ATTEMPTS})
    world.now += timedelta(hours=1)
    assert recover(world) == ["recupero completed"]


def test_late_load_does_not_change_the_current_value():
    # AC4, buco 3
    db, day = DatabaseMemory(), timedelta(days=1)

    def load(slot, capital):
        company = Company(ticker="EGM1", capital=capital)
        db.save(Collected(run_key="x", slot=slot, companies=[company]))

    load(SLOT, 1)
    load(SLOT + 2 * day, 3)
    load(SLOT + day, 2)  # in ritardo
    load(SLOT + 3 * day, 3)  # non è cambiato: nessuna riga
    assert [db.companies["EGM1"][s] for s in sorted(db.companies["EGM1"])] == [1, 2, 3]
