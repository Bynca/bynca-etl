"""Regole di transizione del registro delle run, comuni a tutti gli adapter.

Un adapter fornisce solo `get` e `_transact`, cioè una lettura-modifica-scrittura atomica
sul documento della run; le regole stanno qui, così memoria e Firestore si comportano uguale.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from etl.runs.models import RunRecord, RunStatus

# fn(record attuale o None) -> (nuovo record da salvare o None per non scrivere, risultato)
Transition = Callable[[RunRecord | None], tuple[RunRecord | None, Any]]

_CLOSED = {RunStatus.COMPLETED, RunStatus.SKIPPED}


class TransitionLedger:
    def get(self, run_key: str) -> RunRecord | None:
        raise NotImplementedError

    def _transact(self, run_key: str, fn: Transition) -> Any:
        raise NotImplementedError

    def register(self, record: RunRecord, force: bool = False) -> bool:
        """Registra la run come `queued`. True se va accodata un task."""

        def fn(cur: RunRecord | None):
            if cur is None:
                return record, True
            if force and (cur.status in _CLOSED or cur.status == RunStatus.FAILED):
                return record.model_copy(update={"forced": True, "attempts": cur.attempts}), True
            if cur.status == RunStatus.FAILED:
                return cur.model_copy(update={"status": RunStatus.QUEUED}), True
            return None, False  # già in coda, in corso o chiusa

        return self._transact(record.run_key, fn)

    def claim(
        self, run_key: str, correlation_id: str, now: datetime, lock_ttl: timedelta
    ) -> RunRecord | None:
        """Prende il lucchetto. None se la run è chiusa, assente o con lucchetto valido."""

        def fn(cur: RunRecord | None):
            if cur is None or cur.status in _CLOSED:
                return None, None
            if (
                cur.status == RunStatus.RUNNING
                and cur.lock_expires_at
                and cur.lock_expires_at > now
            ):
                return None, None
            new = cur.model_copy(
                update={
                    "status": RunStatus.RUNNING,
                    "attempts": cur.attempts + 1,
                    "correlation_id": correlation_id,
                    "lock_expires_at": now + lock_ttl,
                    "started_at": now,
                    "error": None,
                }
            )
            return new, new

        return self._transact(run_key, fn)

    def _close(self, run_key: str, correlation_id: str | None, now: datetime, **update) -> bool:
        def fn(cur: RunRecord | None):
            if cur is None:
                return None, False
            if correlation_id is None:  # accodamento fallito: la run non è mai partita
                if cur.status != RunStatus.QUEUED:
                    return None, False
            elif cur.status != RunStatus.RUNNING or cur.correlation_id != correlation_id:
                return None, False  # tentativo superato da uno più recente
            duration = (now - cur.started_at).total_seconds() * 1000 if cur.started_at else None
            new = cur.model_copy(
                update={
                    "finished_at": now,
                    "duration_ms": duration,
                    "lock_expires_at": None,
                    **update,
                }
            )
            return new, True

        return self._transact(run_key, fn)

    def complete(self, run_key: str, correlation_id: str, now: datetime) -> bool:
        return self._close(run_key, correlation_id, now, status=RunStatus.COMPLETED)

    def fail(self, run_key: str, correlation_id: str | None, now: datetime, error: str) -> bool:
        return self._close(run_key, correlation_id, now, status=RunStatus.FAILED, error=error)

    def skip(self, run_key: str, now: datetime, reason: str) -> bool:
        def fn(cur: RunRecord | None):
            if cur is None or cur.status not in (RunStatus.QUEUED, RunStatus.FAILED):
                return None, False
            new = cur.model_copy(
                update={"status": RunStatus.SKIPPED, "reason": reason, "finished_at": now}
            )
            return new, True

        return self._transact(run_key, fn)
