import threading

from etl.runs.ledger import Transition, TransitionLedger
from etl.runs.models import RunRecord, RunStatus


class RunLedgerMemory(TransitionLedger):
    """Registro delle run in memoria, per locale e test."""

    def __init__(self) -> None:
        self._docs: dict[str, RunRecord] = {}
        self._lock = threading.Lock()

    def get(self, run_key: str) -> RunRecord | None:
        doc = self._docs.get(run_key)
        return doc.model_copy() if doc else None

    def unfinished(self) -> list[RunRecord]:
        states = (RunStatus.RUNNING, RunStatus.FAILED)
        return [r for r in self._docs.values() if r.status in states]

    def _transact(self, run_key: str, fn: Transition):
        with self._lock:
            new, result = fn(self.get(run_key))
            if new is not None:
                self._docs[run_key] = new
            return result
