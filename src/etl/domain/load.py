from etl.contracts import TransformedRecord
from etl.ports import StorePort


def load_records_idempotent(store: StorePort, job_id: str, records: list[TransformedRecord]) -> int:
    """Restituisce il numero di record effettivamente inseriti/aggiornati in modo idempotente."""
    return store.upsert_records(job_id=job_id, records=records)
