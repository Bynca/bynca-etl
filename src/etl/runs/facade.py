"""Facade dei task: instrada per `tipo` verso la logica di business."""

import logging
from typing import Any

from etl.contracts import ExtractCommand, JobCreateRequest
from etl.domain.extract import TransientExtractError, extract_items
from etl.domain.load import load_records_idempotent
from etl.domain.transform import transform_items
from etl.ports import StorePort

logger = logging.getLogger("etl.runs.facade")


class UnknownTaskType(LookupError):
    pass


class TaskFacade:
    def __init__(self, store: StorePort, max_retries: int = 3) -> None:
        self.store, self.max_retries = store, max_retries
        self._handlers = {"main": self._main}

    def supports(self, tipo: str) -> bool:
        return tipo in self._handlers

    def run(self, tipo: str, run_key: str, correlation_id: str, params: dict[str, Any]) -> None:
        if not self.supports(tipo):
            raise UnknownTaskType(tipo)
        self._handlers[tipo](run_key, correlation_id, params)

    def _main(self, run_key: str, correlation_id: str, params: dict[str, Any]) -> None:
        """Task monolitico: extract → transform → load nello stesso processo."""
        req = JobCreateRequest(**params)
        cmd = ExtractCommand(
            job_id=run_key,
            idempotency_key=f"{run_key}:extract",
            perimeter=req.perimeter,
            tickers=req.tickers,
            simulate_transient_error=req.simulate_transient_error,
        )
        while True:
            try:
                items = extract_items(cmd)
                break
            except TransientExtractError as exc:
                if cmd.attempt >= self.max_retries:
                    raise
                logger.warning(
                    "Errore transitorio in extract, nuovo tentativo",
                    extra={
                        "stage": "extract",
                        "attempt": cmd.attempt,
                        "error": str(exc),
                        "error_type": type(exc).__name__,
                    },
                )
                cmd = cmd.model_copy(update={"attempt": cmd.attempt + 1})

        records = transform_items(items)
        saved = load_records_idempotent(self.store, run_key, records)
        logger.info(
            "Extract, transform e load completati",
            extra={"stage": "load", "records_count": saved},
        )
