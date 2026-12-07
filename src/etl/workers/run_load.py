import logging
import time

from etl.adapters.queue_memory import InMemoryQueue
from etl.contracts import JobStatus, LoadCommand
from etl.domain.load import load_records_idempotent
from etl.ports import StorePort

logger = logging.getLogger("etl.worker.load")

TOPIC_LOAD = "etl.load"


def process_one_load(queue: InMemoryQueue, store: StorePort) -> bool:
    msg = queue.consume(TOPIC_LOAD)
    if msg is None:
        return False

    idem_key, raw_payload = msg
    cmd = LoadCommand.model_validate(raw_payload)
    start = time.perf_counter()
    store.update_job_status(cmd.job_id, JobStatus.LOADING)

    saved = load_records_idempotent(store, cmd.job_id, cmd.records)
    store.update_job_status(cmd.job_id, JobStatus.COMPLETED)
    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
    logger.info(
        "Caricamento idempotente completato",
        extra={
            "job_id": cmd.job_id,
            "stage": "load",
            "attempt": cmd.attempt,
            "idempotency_key": idem_key,
            "duration_ms": elapsed_ms,
            "records_count": saved,
        },
    )
    return True
