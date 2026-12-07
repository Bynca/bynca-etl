import logging
import time

from etl.adapters.queue_memory import InMemoryQueue
from etl.contracts import JobStatus, LoadCommand, TransformCommand
from etl.domain.transform import transform_items
from etl.ports import StorePort

logger = logging.getLogger("etl.worker.transform")

TOPIC_TRANSFORM = "etl.transform"
TOPIC_LOAD = "etl.load"


def process_one_transform(queue: InMemoryQueue, store: StorePort) -> bool:
    msg = queue.consume(TOPIC_TRANSFORM)
    if msg is None:
        return False

    idem_key, raw_payload = msg
    cmd = TransformCommand.model_validate(raw_payload)
    start = time.perf_counter()
    store.update_job_status(cmd.job_id, JobStatus.TRANSFORMING)

    records = transform_items(cmd.items)
    next_idem = f"{cmd.job_id}:load"
    l_cmd = LoadCommand(
        job_id=cmd.job_id,
        idempotency_key=next_idem,
        records=records,
    )
    queue.publish(TOPIC_LOAD, l_cmd.model_dump(mode="json"), next_idem)
    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
    logger.info(
        "Trasformazione e deduplica completate",
        extra={
            "job_id": cmd.job_id,
            "stage": "transform",
            "attempt": cmd.attempt,
            "idempotency_key": idem_key,
            "duration_ms": elapsed_ms,
            "records_count": len(records),
        },
    )
    return True
