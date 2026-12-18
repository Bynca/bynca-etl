"""Raccolta con bynca-collettore (ADR 0007, #98)."""

import json
import logging
from datetime import UTC, datetime, timedelta
from importlib.metadata import version

import pytest
from collettore.errori import DatoNonValido, ErroreTemporaneo

from etl.adapters.database_memory import DatabaseMemory
from etl.adapters.ledger_memory import RunLedgerMemory
from etl.adapters.taskqueue_memory import InMemoryTaskQueue
from etl.logging import JsonFormatter
from etl.runs.facade import COMANDI_COLLETTORE, TaskFacade
from etl.runs.service import RunService

SLOT = datetime(2026, 12, 18, 13, 30, tzinfo=UTC)
MAIN = "main@2026-12-18T13:30:00+00:00"


@pytest.fixture
def catena(tmp_path):
    queue, db = InMemoryTaskQueue(), DatabaseMemory()
    facade = TaskFacade(tmp_path, db, comandi=COMANDI_COLLETTORE)
    service = RunService(
        RunLedgerMemory(), queue, facade, clock=lambda: SLOT + timedelta(seconds=5)
    )

    def lavora():
        esiti = []
        while queue.tasks:
            task = queue.tasks.pop(0)
            esiti.append((task.flow, service.execute(task)))
        return esiti

    return service, lavora, tmp_path, db


def test_main_raccoglie_con_il_collettore_e_il_caricamento_legge_il_manifest(catena):
    service, lavora, files, db = catena
    service.launch("main", SLOT)
    assert [(f, r.outcome) for f, r in lavora()] == [
        ("main", "completed"),
        ("main-load", "completed"),
    ]
    manifest = json.loads((files / f"run/prova/{MAIN}/manifest.json").read_text())
    assert manifest["run_key"] == MAIN and manifest["file"]
    assert not (files / "prova" / MAIN).exists()  # niente simulazione


def test_il_caricamento_fallisce_se_un_file_non_corrisponde_al_manifest(catena):
    service, lavora, files, _ = catena
    service.launch("main", SLOT)
    service.facade.run("main", MAIN, "c1", {})
    next((files / "run/prova" / MAIN).glob("societa/*.json")).write_text("{}")
    with pytest.raises(ValueError, match="impronta"):
        service.facade.run("main-load", MAIN.replace("main@", "main-load@"), "c2", {})


@pytest.mark.parametrize(("errore", "ritenta"), [(ErroreTemporaneo, True), (DatoNonValido, False)])
def test_solo_un_errore_temporaneo_si_ritenta(catena, monkeypatch, errore, ritenta):
    service, lavora, _, _ = catena

    def guasto(richiesta, cartella):
        raise errore("guasto")

    monkeypatch.setattr("etl.runs.facade.esegui", guasto)
    service.launch("main", SLOT)
    ((flow, risultato),) = lavora()
    assert (risultato.outcome, risultato.retry) == ("failed", ritenta)


def test_gli_eventi_della_raccolta_dicono_collettore_e_comando(catena):
    service, lavora, _, _ = catena
    righe: list[dict] = []
    handler = logging.Handler()
    # il contesto della run si legge mentre la riga nasce, non dopo
    handler.emit = lambda r: righe.append(json.loads(JsonFormatter().format(r)))
    logger = logging.getLogger("etl")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        service.launch("main", SLOT)
        lavora()
    finally:
        logger.removeHandler(handler)
    eventi = [e for e in righe if str(e.get("event", "")).startswith("run.")]
    raccolta = {
        (e["origine"], e["comando"], e["versione_collettore"])
        for e in eventi
        if e["flow"] == "main"
    }
    caricamento = {
        (e["origine"], e["comando"], e.get("versione_collettore"))
        for e in eventi
        if e["flow"] == "main-load"
    }
    assert raccolta == {("collettore", "prova", version("bynca-collettore"))}
    assert caricamento == {("etl", "main-load", None)}
