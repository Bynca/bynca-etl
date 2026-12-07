import logging
import time

from etl.adapters.queue_memory import InMemoryQueue
from etl.contracts import ExtractCommand, JobStatus, TransformCommand
from etl.domain.extract import TransientExtractError, extract_items
from etl.ports import StorePort

logger = logging.getLogger("etl.worker.extract")

TOPIC_EXTRACT = "etl.extract"
TOPIC_TRANSFORM = "etl.transform"


def process_one_extract(
    queue: InMemoryQueue,
    store: StorePort,
    max_retries: int = 3,
) -> bool:
    msg = queue.consume(TOPIC_EXTRACT)
    if msg is None:
        return False

    idem_key, raw_payload = msg
    cmd = ExtractCommand.model_validate(raw_payload)
    start = time.perf_counter()
    store.update_job_status(cmd.job_id, JobStatus.EXTRACTING)

    try:
        items = extract_items(cmd)
    except TransientExtractError as exc:
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        if cmd.attempt < max_retries:
            next_cmd = cmd.model_copy(update={"attempt": cmd.attempt + 1})
            queue.publish(TOPIC_EXTRACT, next_cmd.model_dump(mode="json"), idem_key)
            logger.warning(
                "Retry pianificato per errore transitorio in E",
                extra={
                    "job_id": cmd.job_id,
                    "stage": "extract",
                    "attempt": cmd.attempt,
                    "idempotency_key": idem_key,
                    "duration_ms": elapsed_ms,
                    "error": str(exc),
                },
            )
        else:
            queue.push_dlq(TOPIC_EXTRACT, idem_key, cmd.model_dump(mode="json"))
            store.update_job_status(cmd.job_id, JobStatus.FAILED, error=str(exc))
            logger.error(
                "Messaggio spostato in DLQ dopo esaurimento retry in E",
                extra={
                    "job_id": cmd.job_id,
                    "stage": "extract",
                    "attempt": cmd.attempt,
                    "idempotency_key": idem_key,
                    "duration_ms": elapsed_ms,
                    "error": str(exc),
                },
            )
        return True

    next_idem = f"{cmd.job_id}:transform"
    t_cmd = TransformCommand(
        job_id=cmd.job_id,
        idempotency_key=next_idem,
        items=items,
    )
    queue.publish(TOPIC_TRANSFORM, t_cmd.model_dump(mode="json"), next_idem)
    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
    logger.info(
        "Estrazione completata",
        extra={
            "job_id": cmd.job_id,
            "stage": "extract",
            "attempt": cmd.attempt,
            "idempotency_key": idem_key,
            "duration_ms": elapsed_ms,
            "records_count": len(items),
        },
    )
    return True
