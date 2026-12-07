import argparse
import logging
import signal
import time

from etl.adapters.queue_memory import InMemoryQueue
from etl.adapters.queue_redis import QueueRedis
from etl.adapters.store_sqlite import StoreSQLite
from etl.config import get_settings
from etl.logging import configure_logging
from etl.workers.run_extract import process_one_extract
from etl.workers.run_load import process_one_load
from etl.workers.run_transform import process_one_transform

logger = logging.getLogger("etl.worker.cli")

_RUNNING = True


def _handle_signal(signum: int, _frame: object) -> None:
    global _RUNNING
    logger.info("Ricevuto segnale di arresto", extra={"stage": "shutdown", "error": str(signum)})
    _RUNNING = False


def build_queue(backend: str, redis_url: str) -> QueueRedis | InMemoryQueue:
    if backend.lower() == "redis":
        return QueueRedis(redis_url=redis_url)
    return InMemoryQueue()


def run_worker(stage: str, poll_interval_s: float = 0.25) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    queue = build_queue(settings.queue_backend, settings.redis_url)
    store = StoreSQLite(settings.sqlite_path)

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    logger.info("Worker avviato", extra={"stage": stage})

    while _RUNNING:
        worked = False
        if stage == "extract":
            worked = process_one_extract(queue, store, max_retries=settings.max_retries)
        elif stage == "transform":
            worked = process_one_transform(queue, store)
        elif stage == "load":
            worked = process_one_load(queue, store)
        else:
            raise ValueError(f"Stage non supportato: {stage}")

        if not worked:
            time.sleep(poll_interval_s)

    logger.info("Worker arrestato in modo pulito", extra={"stage": stage})


def main() -> None:
    parser = argparse.ArgumentParser(description="EGM Mini ETL Worker Runner")
    parser.add_argument("stage", choices=["extract", "transform", "load"])
    parser.add_argument("--poll-interval", type=float, default=0.25)
    args = parser.parse_args()
    run_worker(stage=args.stage, poll_interval_s=args.poll_interval)


if __name__ == "__main__":
    main()
