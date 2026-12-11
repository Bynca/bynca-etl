from google.cloud import firestore

from etl.runs.ledger import Transition, TransitionLedger
from etl.runs.models import RunRecord, RunStatus


class RunLedgerFirestore(TransitionLedger):
    """Registro delle run su Firestore: documento `runs/{run_key}`, transizioni in transazione."""

    def __init__(self, project: str | None = None, collection: str = "runs", client=None) -> None:
        self._client = client or firestore.Client(project=project)
        self._collection = self._client.collection(collection)

    @staticmethod
    def _to_record(snap) -> RunRecord | None:
        return RunRecord.model_validate(snap.to_dict()) if snap.exists else None

    def get(self, run_key: str) -> RunRecord | None:
        return self._to_record(self._collection.document(run_key).get())

    def unfinished(self) -> list[RunRecord]:
        states = [RunStatus.RUNNING.value, RunStatus.FAILED.value]
        query = self._collection.where(filter=firestore.FieldFilter("status", "in", states))
        return [RunRecord.model_validate(snap.to_dict()) for snap in query.stream()]

    def _transact(self, run_key: str, fn: Transition):
        ref = self._collection.document(run_key)

        @firestore.transactional
        def run(transaction):
            new, result = fn(self._to_record(ref.get(transaction=transaction)))
            if new is not None:
                data = new.model_dump()
                data["status"] = new.status.value
                transaction.set(ref, data)
            return result

        return run(self._client.transaction())
