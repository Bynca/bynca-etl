"""Facade dei task: instrada per `tipo` verso la logica di business."""

import logging
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from etl.contracts import Collected, ExtractCommand, JobCreateRequest
from etl.domain.extract import TransientExtractError
from etl.domain.simulation import collect
from etl.ports import DatabasePort

logger = logging.getLogger("etl.runs.facade")

LOAD = "-load"  # il caricamento di un flusso si chiama <flusso>-load

# PDF valido e vuoto: serve solo a provare che l'archivio conserva file binari.
EMPTY_PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


class UnknownTaskType(LookupError):
    pass


class TaskFacade:
    """Un flusso raccoglie e salva nell'archivio; `<flusso>-load` carica nel database (#53, #57).

    `main` c'è sempre: è la prova finale dei rilasci. Gli altri li dà la configurazione.
    """

    def __init__(
        self,
        files_dir: str | Path,
        database: DatabasePort,
        max_retries: int = 3,
        flows: Iterable[str] = (),
    ) -> None:
        self.files_dir, self.database = Path(files_dir), database
        self.max_retries = max_retries
        self._flows = {"main", *flows}

    def supports(self, tipo: str) -> bool:
        return tipo.removesuffix(LOAD) in self._flows

    def run(
        self, tipo: str, run_key: str, correlation_id: str, params: dict[str, Any]
    ) -> str | None:
        """Esegue il task. Restituisce il flusso da lanciare dopo, se c'è."""
        if not self.supports(tipo):
            raise UnknownTaskType(tipo)
        if tipo.endswith(LOAD):
            return self._load(run_key, params)
        self._collect(run_key, params)
        return tipo + LOAD

    def _folder(self, run_key: str) -> Path:
        # la run_key diventa una cartella: solo i caratteri previsti, niente "/" o ".."
        if not re.fullmatch(r"[a-z0-9-]+@[0-9T:+-]+", run_key):
            raise ValueError(f"run_key non valida: {run_key}")
        return self.files_dir / "prova" / run_key

    def _collect(self, run_key: str, params: dict[str, Any]) -> None:
        req = JobCreateRequest(**params)
        folder = self._folder(run_key)
        data_file = folder / "dati.json"
        if data_file.exists():
            # raccogliere costa (crediti del crawler): se i file ci sono già non si rifà
            logger.info("Raccolta già fatta: riuso i file", extra={"stage": "extract"})
            return

        cmd = ExtractCommand(
            job_id=run_key,
            idempotency_key=f"{run_key}:extract",
            perimeter=req.perimeter,
            tickers=req.tickers,
            simulate_transient_error=req.simulate_transient_error,
        )
        while True:
            try:
                data = collect(run_key, cmd, req.argomenti)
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

        folder.mkdir(parents=True, exist_ok=True)
        lines = [f"- {a.ticker}: {a.normalized_title}" for a in data.announcements]
        (folder / "comunicati.md").write_text("\n".join(["# Comunicati", "", *lines, ""]))
        (folder / "comunicati.pdf").write_bytes(EMPTY_PDF)
        # per ultimo: la sua presenza vuol dire che la raccolta è completa
        data_file.write_text(data.model_dump_json(indent=2))
        logger.info(
            "Raccolta salvata nell'archivio",
            extra={
                "stage": "transform",
                "records_count": len(data.announcements) + len(data.prices) + len(data.companies),
            },
        )

    def _load(self, run_key: str, params: dict[str, Any]) -> None:
        folder = self._folder(run_key.replace(f"{LOAD}@", "@", 1))
        data = Collected.model_validate_json((folder / "dati.json").read_text())
        if params.get("simulate_load_error"):
            # fallisce solo la prima volta, come un database che poi torna su
            marker = folder / "errore-simulato"
            if not marker.exists():
                marker.touch()
                raise ConnectionError("database non raggiungibile (errore simulato)")
        new = self.database.save(data)
        logger.info("Caricamento completato", extra={"stage": "load", "records_count": new})
