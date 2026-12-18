"""Lancio e esecuzione delle run (ADR 0001): idempotenza del lancio, serializzazione, MAX_WAIT."""

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from etl.logging import log_context
from etl.ports import RunLedgerPort, TaskFacadePort, TaskQueuePort
from etl.runs.models import RunRecord, RunStatus, TaskPayload

logger = logging.getLogger("etl.runs")

RECOVERY = "recupero"  # il flusso che rilancia quello che è rimasto indietro (#57)
RECOVERY_DELAY = timedelta(minutes=10)
MAX_ATTEMPTS = 10  # oltre, il problema non è passeggero: serve una persona


@dataclass(frozen=True)
class LaunchResult:
    run_key: str
    enqueued: bool


@dataclass(frozen=True)
class ExecResult:
    run_key: str
    outcome: str  # completed | failed | skipped | duplicate
    correlation_id: str | None = None
    error: str | None = None
    retry: bool = True  # False: errore che ritentare non risolve (ADR 0007 §9)


def normalize_slot(slot: datetime) -> datetime:
    """Slot in UTC al minuto: i secondi di ritardo dello Scheduler non entrano nella chiave."""
    if slot.tzinfo is None:
        raise ValueError("lo slot deve avere un fuso orario")
    return slot.astimezone(UTC).replace(second=0, microsecond=0)


def make_run_key(flow: str, slot: datetime) -> str:
    return f"{flow}@{normalize_slot(slot).isoformat()}"


class RunService:
    def __init__(
        self,
        ledger: RunLedgerPort,
        queue: TaskQueuePort,
        facade: TaskFacadePort,
        max_wait: timedelta = timedelta(minutes=15),
        lock_ttl: timedelta = timedelta(minutes=25),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.ledger, self.queue, self.facade = ledger, queue, facade
        self.max_wait, self.lock_ttl, self.clock = max_wait, lock_ttl, clock

    def slot_from_schedule_time(self, schedule_time: datetime, flow: str) -> datetime:
        """Slot da `X-CloudScheduler-ScheduleTime`.

        Un lancio manuale dello Scheduler manda l'orario della prossima esecuzione (#28):
        se è nel futuro si usa l'ora attuale, così lo slot programmato resta libero.
        """
        now = self.clock()
        if schedule_time <= now:
            return schedule_time
        logger.info(
            "Lancio manuale dello Scheduler: slot = ora attuale",
            extra={
                "flow": flow,
                "event": "run.manual",
                "reason": f"schedule_time futuro {schedule_time.isoformat()}",
            },
        )
        return now

    def launch(
        self,
        flow: str,
        slot: datetime,
        force: bool = False,
        params: dict[str, Any] | None = None,
        target_base_url: str | None = None,
        chained: bool = False,
    ) -> LaunchResult:
        slot = normalize_slot(slot)
        run_key = make_run_key(flow, slot)
        now = self.clock()
        record = RunRecord(
            run_key=run_key,
            flow=flow,
            slot=slot,
            status=RunStatus.QUEUED,
            queued_at=now,
            forced=force,
            chained=chained,
            params=params or {},
        )
        log = {"run_key": run_key, "flow": flow, **self.facade.campi_log(flow)}
        if not self.ledger.register(record, force=force):
            logger.info(
                "Run già registrata: nessun nuovo task",
                extra={**log, "event": "run.duplicate", "reason": "already_registered"},
            )
            return LaunchResult(run_key, enqueued=False)

        payload = TaskPayload(
            run_key=run_key, flow=flow, tipo=flow, forced=force, params=record.params
        )
        try:
            self.queue.enqueue(payload, target_base_url)
        except Exception as exc:
            self.ledger.fail(run_key, None, self.clock(), f"accodamento fallito: {exc}")
            logger.exception("Accodamento fallito", extra={**log, "event": "run.failed"})
            raise
        logger.info("Run in coda", extra={**log, "event": "run.queued", "forced": force})
        return LaunchResult(run_key, enqueued=True)

    def supports(self, flow: str) -> bool:
        return flow == RECOVERY or self.facade.supports(flow)

    def recover(self, target_base_url: str | None = None) -> list[str]:
        """Rilancia i caricamenti falliti e le run appese. Restituisce le run_key rilanciate.

        Una raccolta fallita no: rifarla costa crediti, lo decide una persona.
        """
        now, relaunched = self.clock(), []
        for record in self.ledger.unfinished():
            if record.attempts >= MAX_ATTEMPTS or record.flow == RECOVERY:
                continue
            if record.status == RunStatus.RUNNING:
                if record.lock_expires_at is None or record.lock_expires_at > now:
                    continue  # sta davvero girando
                error = "interrotta: il programma si è fermato a metà"
                if not self.ledger.fail(record.run_key, record.correlation_id, now, error):
                    continue
                logger.error(
                    "Run fallita",
                    extra={
                        "run_key": record.run_key,
                        "flow": record.flow,
                        **self.facade.campi_log(record.flow),
                        "event": "run.failed",
                        "error": error,
                        "error_type": "Interrotta",
                    },
                )
            elif not record.flow.endswith("-load"):
                continue
            elif record.finished_at and now - record.finished_at < RECOVERY_DELAY:
                continue  # Cloud Tasks potrebbe stare ancora ritentando
            launched = self.launch(
                record.flow,
                record.slot,
                force=True,
                params=record.params,
                target_base_url=target_base_url,
                chained=record.chained,
            )
            if launched.enqueued:
                relaunched.append(record.run_key)
        logger.info(
            "Recupero: run rilanciate", extra={"stage": "recover", "records_count": len(relaunched)}
        )
        return relaunched

    def execute(self, payload: TaskPayload, target_base_url: str | None = None) -> ExecResult:
        run_key, now = payload.run_key, self.clock()
        log: dict[str, Any] = {
            "run_key": run_key,
            "flow": payload.flow,
            "task_type": payload.tipo,
            **self.facade.campi_log(payload.flow),
        }
        record = self.ledger.get(run_key)
        if record is None:
            logger.warning(
                "Task per una run sconosciuta",
                extra={**log, "event": "run.duplicate", "reason": "unknown_run"},
            )
            return ExecResult(run_key, "duplicate")

        # Le run forzate aspettano dall'accodamento, le altre dallo slot programmato. Quelle
        # lanciate da un'altra run non si saltano: il lavoro a monte è già stato fatto.
        waited_from = record.queued_at if record.forced else record.slot
        if (
            not record.chained
            and record.status in (RunStatus.QUEUED, RunStatus.FAILED)
            and now - waited_from > self.max_wait
        ):
            if self.ledger.skip(run_key, now, "max_wait"):
                logger.warning(
                    "Run saltata: attesa oltre MAX_WAIT",
                    extra={**log, "event": "run.skipped", "reason": "max_wait"},
                )
                return ExecResult(run_key, "skipped")

        correlation_id = str(uuid.uuid4())
        log["correlation_id"] = correlation_id
        claimed = self.ledger.claim(run_key, correlation_id, now, self.lock_ttl)
        if claimed is None:
            # Duplicato, non esito: lo stato non cambia (ADR 0004, modifica 2026-12-10).
            current = self.ledger.get(run_key)
            running = current is not None and current.status == RunStatus.RUNNING
            logger.info(
                "Run già in corso o chiusa: duplicato",
                extra={
                    **log,
                    "event": "run.duplicate",
                    "reason": "running" if running else "closed",
                },
            )
            return ExecResult(run_key, "duplicate")

        with log_context(**log):
            return self._run(payload, claimed, correlation_id, target_base_url)

    def _run(
        self,
        payload: TaskPayload,
        record: RunRecord,
        correlation_id: str,
        target_base_url: str | None,
    ) -> ExecResult:
        """Esegue la run col lucchetto preso: ogni riga di log riporta il contesto della run."""
        run_key = payload.run_key
        logger.info("Run avviata", extra={"event": "run.started", "attempt": record.attempts})
        start = time.perf_counter()
        try:
            if payload.flow == RECOVERY:
                next_flow = None
                self.recover(target_base_url)
            else:
                next_flow = self.facade.run(payload.tipo, run_key, correlation_id, payload.params)
            if next_flow:
                # dentro il try: se il lancio fallisce, questa run fallisce e si ritenta
                self.launch(
                    next_flow,
                    record.slot,
                    force=payload.forced,
                    params=payload.params,
                    target_base_url=target_base_url,
                    chained=True,
                )
        except Exception as exc:
            self.ledger.fail(run_key, correlation_id, self.clock(), str(exc))
            logger.exception(
                "Run fallita",
                # error_type è la colonna "causa" nella dashboard
                extra={"event": "run.failed", "error": str(exc), "error_type": type(exc).__name__},
            )
            retry = getattr(exc, "retry", True)
            return ExecResult(run_key, "failed", correlation_id, str(exc), retry)

        self.ledger.complete(run_key, correlation_id, self.clock())
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.info(
            "Run completata",
            extra={"event": "run.completed", "duration_ms": duration_ms},
        )
        return ExecResult(run_key, "completed", correlation_id)
