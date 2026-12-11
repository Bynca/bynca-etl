"""Catena raccolta → archivio → caricamento (#53)."""

from datetime import UTC, datetime, timedelta

import pytest

from etl.adapters.database_memory import DatabaseMemory
from etl.adapters.ledger_memory import RunLedgerMemory
from etl.adapters.taskqueue_memory import InMemoryTaskQueue
from etl.domain import simulation
from etl.runs.facade import TaskFacade
from etl.runs.models import RunStatus
from etl.runs.service import RunService

SLOT = datetime(2026, 12, 11, 10, 15, tzinfo=UTC)
MAIN, LOAD = "main@2026-12-11T10:15:00+00:00", "main-load@2026-12-11T10:15:00+00:00"


class Chain:
    def __init__(self, tmp_path) -> None:
        self.now = SLOT + timedelta(seconds=5)
        self.files = tmp_path
        self.ledger, self.queue, self.db = RunLedgerMemory(), InMemoryTaskQueue(), DatabaseMemory()
        self.service = RunService(
            self.ledger, self.queue, TaskFacade(tmp_path, self.db), clock=lambda: self.now
        )

    def launch(self, slot=SLOT, **params):
        return self.service.launch("main", slot, params=params)

    def work(self):
        """Consegna i task in coda, anche quelli che nascono strada facendo."""
        outcomes = []
        while self.queue.tasks:
            task = self.queue.tasks.pop(0)
            outcomes.append((task.flow, self.service.execute(task).outcome))
        return outcomes


@pytest.fixture
def chain(tmp_path):
    return Chain(tmp_path)


@pytest.fixture
def collections(monkeypatch):
    """Quante volte si è raccolto davvero."""
    calls = []
    real = simulation.collect
    monkeypatch.setattr(
        "etl.runs.facade.collect", lambda key, *args: calls.append(key) or real(key, *args)
    )
    return calls


def test_collection_saves_the_files_then_loads_them(chain):
    chain.launch()
    assert chain.work() == [("main", "completed"), ("main-load", "completed")]
    folder = chain.files / "prova" / MAIN
    assert {f.name for f in folder.iterdir()} == {"dati.json", "comunicati.md", "comunicati.pdf"}
    assert len(chain.db.announcements) == 3 and len(chain.db.prices) == 3


def test_same_run_twice_makes_no_duplicates(chain, collections):
    # AC2 e AC6: la seconda volta non si raccoglie e non si scrive niente
    chain.launch()
    chain.work()
    chain.service.launch("main", SLOT, force=True)
    assert chain.work() == [("main", "completed"), ("main-load", "completed")]
    assert len(collections) == 1
    assert len(chain.db.announcements) == 3 and len(chain.db.prices) == 3


def test_announcements_already_seen_are_not_written_again(chain):
    # AC3: un'altra run scrive solo i prezzi nuovi
    chain.launch()
    chain.work()
    chain.now += timedelta(minutes=15)
    chain.launch(SLOT + timedelta(minutes=15))
    chain.work()
    assert len(chain.db.announcements) == 3 and len(chain.db.prices) == 6
    assert set(chain.db.announcements.values()) == {MAIN}


def test_when_the_load_fails_only_the_load_is_retried(chain, collections):
    # AC4
    chain.launch(simulate_load_error=True)
    chain.service.execute(chain.queue.tasks.pop(0))
    load = chain.queue.tasks.pop(0)
    assert chain.service.execute(load).outcome == "failed"
    assert chain.service.execute(load).outcome == "completed"  # il ritentativo di Cloud Tasks
    assert chain.ledger.get(MAIN).attempts == 1 and chain.ledger.get(LOAD).attempts == 2
    assert len(collections) == 1 and len(chain.db.prices) == 3


def test_load_is_never_skipped_for_waiting_too_long(chain):
    chain.launch()
    chain.service.execute(chain.queue.tasks.pop(0))
    chain.now += timedelta(hours=2)
    assert chain.work() == [("main-load", "completed")]


def test_collection_fails_if_the_load_cannot_be_queued(chain, collections):
    # AC6: si ritenta, ma senza raccogliere di nuovo
    chain.launch()
    task = chain.queue.tasks.pop(0)
    enqueue, chain.queue.enqueue = chain.queue.enqueue, _broken
    assert chain.service.execute(task).outcome == "failed"
    chain.queue.enqueue = enqueue
    assert chain.service.execute(task).outcome == "completed"
    assert chain.work() == [("main-load", "completed")]
    assert len(collections) == 1
    assert chain.ledger.get(LOAD).status == RunStatus.COMPLETED


def _broken(payload, target_base_url=None):
    raise ConnectionError("Cloud Tasks non raggiungibile")


def test_run_key_cannot_escape_the_archive(chain):
    with pytest.raises(ValueError):
        chain.service.facade.run("main", "main@../../etc", "c", {})
