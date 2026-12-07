import logging
import uuid

from fastapi import FastAPI, HTTPException, Request, status

from etl.adapters.queue_memory import InMemoryQueue
from etl.adapters.queue_redis import QueueRedis
from etl.adapters.store_sqlite import StoreSQLite
from etl.config import get_settings
from etl.contracts import ExtractCommand, JobCreateRequest, JobStatus
from etl.logging import configure_logging
from etl.workers.run_extract import TOPIC_EXTRACT

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger("etl.api")

app = FastAPI(title="EGM Mini ETL", version="0.3.0")


def _build_queue() -> QueueRedis | InMemoryQueue:
    if settings.queue_backend.lower() == "redis":
        return QueueRedis(redis_url=settings.redis_url)
    return InMemoryQueue()


def _init_state(app_instance: FastAPI) -> None:
    if not hasattr(app_instance.state, "queue"):
        app_instance.state.queue = _build_queue()
    if not hasattr(app_instance.state, "store"):
        app_instance.state.store = StoreSQLite(settings.sqlite_path)


_init_state(app)


@app.get("/health")
def health(request: Request) -> dict[str, str]:
    _init_state(request.app)
    queue = request.app.state.queue
    if isinstance(queue, QueueRedis) and not queue.ping():
        raise HTTPException(status_code=503, detail="Redis non raggiungibile")
    return {"status": "ok", "env": settings.app_env, "queue": settings.queue_backend}


@app.post("/jobs", status_code=status.HTTP_202_ACCEPTED)
def create_job(req: JobCreateRequest, request: Request) -> dict[str, str]:
    _init_state(request.app)
    queue = request.app.state.queue
    store: StoreSQLite = request.app.state.store

    job_id = str(uuid.uuid4())
    idem_key = f"{job_id}:extract"

    store.create_job(job_id, JobStatus.QUEUED)
    cmd = ExtractCommand(
        job_id=job_id,
        idempotency_key=idem_key,
        perimeter=req.perimeter,
        tickers=req.tickers,
        simulate_transient_error=req.simulate_transient_error,
    )
    queue.publish(TOPIC_EXTRACT, cmd.model_dump(mode="json"), idem_key)
    logger.info(
        "Job ingaggiato e messo in coda",
        extra={
            "job_id": job_id,
            "stage": "ingest",
            "idempotency_key": idem_key,
        },
    )
    return {"job_id": job_id, "status": JobStatus.QUEUED.value}


@app.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request) -> dict[str, str | None]:
    _init_state(request.app)
    store: StoreSQLite = request.app.state.store
    job = store.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job non trovato")
    return job
