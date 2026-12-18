import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from etl.adapters.database_memory import DatabaseMemory
from etl.adapters.ledger_memory import RunLedgerMemory
from etl.adapters.taskqueue_memory import InMemoryTaskQueue
from etl.config import get_settings
from etl.logging import TRACE_FIELD, configure_logging, log_context, trace_field
from etl.ports import DatabasePort
from etl.runs.facade import COMANDI_COLLETTORE, VERSIONE_COLLETTORE, TaskFacade
from etl.runs.models import TaskPayload
from etl.runs.service import RunService

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger("etl.api")

app = FastAPI(title="EGM Mini ETL", version="0.3.0")


@app.middleware("http")
async def trace_log_context(request: Request, call_next):
    trace = trace_field(request.headers.get("x-cloud-trace-context"), settings.gcp_project_id)
    with log_context(**{TRACE_FIELD: trace}):
        return await call_next(request)


def _build_database() -> DatabasePort:
    url = settings.database_url.get_secret_value()
    if not url:
        return DatabaseMemory()
    from etl.adapters.database_postgres import DatabasePostgres

    return DatabasePostgres(url)


def _build_run_service() -> RunService:
    if settings.run_ledger_backend.lower() == "firestore":
        from etl.adapters.ledger_firestore import RunLedgerFirestore

        ledger = RunLedgerFirestore(project=settings.gcp_project_id or None)
    else:
        ledger = RunLedgerMemory()

    if settings.task_queue_backend.lower() == "cloudtasks":
        from etl.adapters.taskqueue_cloudtasks import TaskQueueCloudTasks

        queue = TaskQueueCloudTasks(
            settings.gcp_project_id, settings.gcp_region, settings.tasks_invoker_sa
        )
    else:
        queue = InMemoryTaskQueue()

    service = RunService(
        ledger,
        queue,
        TaskFacade(
            settings.files_dir,
            _build_database(),
            max_retries=settings.max_retries,
            flows=[f.strip() for f in settings.flows.split(",") if f.strip()],
            comandi=COMANDI_COLLETTORE,
        ),
        max_wait=timedelta(minutes=settings.max_wait_minutes),
        lock_ttl=timedelta(minutes=settings.lock_ttl_minutes),
    )
    if isinstance(queue, InMemoryTaskQueue):
        queue.handler = service.execute  # modalità inline: il task gira subito
    return service


def _init_state(app_instance: FastAPI) -> None:
    if not hasattr(app_instance.state, "run_service"):
        app_instance.state.run_service = _build_run_service()


_init_state(app)


@app.get("/health")
def health(request: Request) -> dict[str, str]:
    _init_state(request.app)
    files_dir = Path(settings.files_dir)
    try:
        files_dir.mkdir(parents=True, exist_ok=True)
        (files_dir / ".prova").touch()
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Archivio dei file non scrivibile") from exc
    return {"status": "ok", "env": settings.app_env, "collettore": VERSIONE_COLLETTORE}


class RunRequest(BaseModel):
    flow: str = Field(default="main", pattern=r"^[a-z0-9-]+$")
    slot: datetime | None = None  # obbligatorio nei lanci manuali, senza header dello Scheduler
    force: bool = False
    params: dict[str, Any] = Field(default_factory=dict)


def _target(request: Request) -> str:
    """Indirizzo a cui Cloud Tasks consegna i task: questo stesso servizio."""
    return settings.tasks_target_url or f"https://{request.headers.get('host', '')}"


@app.post("/runs", status_code=status.HTTP_202_ACCEPTED)
def create_run(
    req: RunRequest,
    request: Request,
    x_cloudscheduler_scheduletime: str | None = Header(default=None),
) -> dict[str, Any]:
    _init_state(request.app)
    service: RunService = request.app.state.run_service
    slot = req.slot
    if slot is None and x_cloudscheduler_scheduletime:
        try:
            slot = datetime.fromisoformat(x_cloudscheduler_scheduletime)
        except ValueError as exc:
            raise HTTPException(422, "X-CloudScheduler-ScheduleTime non valido") from exc
        if slot.tzinfo is not None:
            slot = service.slot_from_schedule_time(slot, req.flow)
    if slot is None or slot.tzinfo is None:
        raise HTTPException(422, "slot mancante o senza fuso orario")

    if not service.supports(req.flow):
        raise HTTPException(422, f"Flusso sconosciuto: {req.flow}")

    result = service.launch(req.flow, slot, req.force, req.params, _target(request))
    record = service.ledger.get(result.run_key)
    return {
        "run_key": result.run_key,
        "enqueued": result.enqueued,
        "status": record.status.value if record else None,
    }


@app.post("/tasks/{tipo}")
def run_task(tipo: str, payload: TaskPayload, request: Request) -> JSONResponse:
    _init_state(request.app)
    service: RunService = request.app.state.run_service
    if payload.tipo != tipo or not service.supports(tipo):
        raise HTTPException(404, f"Tipo di task sconosciuto: {tipo}")
    result = service.execute(payload, _target(request))
    body = {"run_key": result.run_key, "outcome": result.outcome, "error": result.error}
    # 500 sui fallimenti: Cloud Tasks ritenta secondo la configurazione della coda. Un errore
    # che ritentare non risolve (dato non valido, budget, configurazione) chiude il task con 200.
    code = 500 if result.outcome == "failed" and result.retry else 200
    return JSONResponse(status_code=code, content=body)
