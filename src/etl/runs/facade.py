"""Facade dei task: instrada per `tipo` verso la logica di business."""

import hashlib
import logging
import re
from collections.abc import Iterable, Mapping
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

from collettore import Esito, Richiesta, esegui
from collettore.errori import ErroreCollettore, ErroreTemporaneo

from etl.contracts import Collected, ExtractCommand, JobCreateRequest
from etl.domain.extract import TransientExtractError
from etl.domain.simulation import collect
from etl.ports import DatabasePort

logger = logging.getLogger("etl.runs.facade")

LOAD = "-load"  # il caricamento di un flusso si chiama <flusso>-load

# Flussi che raccolgono con un comando di bynca-collettore (ADR 0007, #98); gli altri sono simulati.
COMANDI_COLLETTORE = {"main": "prova"}
# La versione installata, scelta dal tag in pyproject.toml (ADR 0009).
VERSIONE_COLLETTORE = version("bynca-collettore")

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
        comandi: Mapping[str, str] | None = None,
    ) -> None:
        self.files_dir, self.database = Path(files_dir), database
        self.max_retries = max_retries
        self._flows = {"main", *flows}
        self.comandi = dict(comandi or {})

    def supports(self, tipo: str) -> bool:
        return tipo.removesuffix(LOAD) in self._flows

    def run(
        self, tipo: str, run_key: str, correlation_id: str, params: dict[str, Any]
    ) -> str | None:
        """Esegue il task. Restituisce il flusso da lanciare dopo, se c'è."""
        if not self.supports(tipo):
            raise UnknownTaskType(tipo)
        comando = self.comandi.get(tipo.removesuffix(LOAD))
        if tipo.endswith(LOAD):
            if comando:
                return self._controlla_manifest(comando, run_key)
            return self._load(run_key, params)
        if comando:
            self._raccogli(comando, run_key, correlation_id)
        else:
            self._collect(run_key, params)
        return tipo + LOAD

    def campi_log(self, flow: str) -> dict[str, str]:
        """Origine, comando e versione negli eventi `run.*` di una raccolta (#95, #98)."""
        comando = self.comandi.get(flow)
        # sempre esplicito: un lancio fatto dentro un'altra run non eredita il suo contesto
        return (
            {
                "origine": "collettore",
                "comando": comando,
                "versione_collettore": VERSIONE_COLLETTORE,
            }
            if comando
            else {"origine": "etl", "comando": flow}
        )

    def _raccogli(self, comando: str, run_key: str, correlation_id: str) -> None:
        self._folder(run_key)  # valida la run_key prima di farne una cartella
        slot = datetime.fromisoformat(run_key.split("@", 1)[1])  # run_key = <flusso>@<slot>
        richiesta = Richiesta(
            run_key=run_key, correlation_id=correlation_id, comando=comando, slot=slot
        )
        try:
            esito = esegui(richiesta, self.files_dir)
        except ErroreCollettore as errore:
            # ADR 0007 §9: si ritenta solo un errore temporaneo, e lo fa la coda
            errore.retry = isinstance(errore, ErroreTemporaneo)
            raise
        logger.info(
            "Raccolta del collettore salvata",
            extra={"stage": "extract", "records_count": len(esito.file)},
        )

    def _controlla_manifest(self, comando: str, run_key: str) -> None:
        """Inizio della #68: il caricamento legge il manifest e controlla file e impronte."""
        raccolta = self._folder(run_key.replace(f"{LOAD}@", "@", 1)).name
        manifest = self.files_dir / "run" / comando / raccolta / "manifest.json"
        esito = Esito.model_validate_json(manifest.read_bytes())
        for file in esito.file:
            if (
                hashlib.sha256((self.files_dir / file.percorso).read_bytes()).hexdigest()
                != file.sha256
            ):
                raise ValueError(f"impronta diversa da quella del manifest: {file.percorso}")
        logger.info(
            "Manifest del collettore controllato",
            extra={"stage": "load", "records_count": len(esito.file)},
        )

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
