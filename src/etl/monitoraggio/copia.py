"""Un giro della copia: ogni fonte riparte dal suo ultimo punto letto (`sincronizzazioni`)."""

import logging
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from etl.orario import ora_italiana

logger = logging.getLogger(__name__)

Riga = dict[str, Any]

# Tabella -> colonne della chiave. Su `eventi` solo aggiunte, sulle altre upsert (ADR 0006).
CHIAVI: dict[str, tuple[str, ...]] = {
    "eventi": ("insert_id",),
    "run": ("run_key",),
    "flussi": ("flusso",),
    "costi_giorno": ("giorno", "voce"),
    "stabilita_ora": ("ora", "misura"),
    "incidenti": ("id",),
}
SOLO_AGGIUNTE = {"eventi"}

MARGINE = timedelta(minutes=10)  # log e documenti che arrivano in ritardo
CONSERVAZIONE = timedelta(days=396)  # 13 mesi
INIZIO = timedelta(days=2)  # al primo giro: storico di metriche e incidenti da copiare
ORE_DA_RIFARE = timedelta(hours=3)  # le metriche dell'ultima ora si assestano dopo qualche minuto
TESTO_MAX = 200  # messaggi d'errore tagliati: su Supabase non esce il testo integrale


class Fonti(Protocol):
    def eventi(self, dal: datetime) -> list[Riga]: ...
    def run(self, run_keys: list[str]) -> list[Riga]: ...
    def flussi(self) -> dict[str, dict[str, str]]: ...
    def costi(self, adesso: datetime) -> dict[str, float]: ...
    def stabilita(self, dal: datetime, al: datetime) -> list[Riga]: ...
    def incidenti(self, dal: datetime) -> list[Riga]: ...


class Destinazione(Protocol):
    def punto(self, fonte: str) -> datetime | None: ...
    def chiavi(self, tabella: str) -> set[tuple]: ...
    def run_key_copiate_dopo(self, punto: datetime | None) -> list[str]: ...
    def scrivi(
        self, fonte: str, tabella: str, righe: list[Riga], punto: datetime, adesso: datetime
    ) -> None: ...
    def errore(self, fonte: str, messaggio: str, adesso: datetime) -> None: ...
    def pulisci(self, prima: datetime) -> None: ...


def taglia(testo: str | None) -> str | None:
    return None if testo is None else testo[:TESTO_MAX]


def _ora_intera(istante: datetime) -> datetime:
    return istante.replace(minute=0, second=0, microsecond=0)


def giro(fonti: Fonti, dest: Destinazione, adesso: datetime | None = None) -> list[str]:
    """Copia ogni fonte; una fonte che fallisce non ferma le altre. Restituisce le fonti fallite."""
    adesso = adesso or datetime.now(UTC)

    def eventi(punto):
        righe = fonti.eventi((punto or adesso - CONSERVAZIONE) - MARGINE)
        # `copiato`: il giro che l'ha scritto, per sapere quali run rileggere
        return [{**r, "copiato": adesso} for r in righe], max(
            (r["ora"] for r in righe), default=punto
        )

    def run(punto):
        # solo le run con eventi copiati dopo l'ultimo giro riuscito di questa fonte: sono
        # le uniche il cui documento può essere cambiato (ogni passaggio di stato scrive un evento)
        return fonti.run(dest.run_key_copiate_dopo(punto)), adesso

    def flussi(_punto):
        attivi = fonti.flussi()
        righe = [
            {"flusso": nome, "orario": f["orario"], "descrizione": f["quando"], "attivo": True}
            for nome, f in attivi.items()
        ]
        tolti = {k for (k,) in dest.chiavi("flussi")} - attivi.keys()
        return righe + [{"flusso": nome, "attivo": False} for nome in sorted(tolti)], adesso

    def costi(_punto):
        giorno = ora_italiana(adesso).date()
        righe = [
            {"giorno": giorno, "voce": voce, "euro_30_giorni": euro}
            for voce, euro in fonti.costi(adesso).items()
        ]
        return righe, adesso

    def stabilita(punto):
        dal = _ora_intera(min(punto or adesso - INIZIO, adesso - ORE_DA_RIFARE))
        return fonti.stabilita(dal, _ora_intera(adesso)), adesso

    def incidenti(punto):
        return fonti.incidenti((punto or adesso - INIZIO) - MARGINE), adesso

    passi: Iterable[tuple[str, str, Callable]] = [
        ("eventi", "eventi", eventi),
        ("run", "run", run),
        ("flussi", "flussi", flussi),
        ("costi", "costi_giorno", costi),
        ("stabilita", "stabilita_ora", stabilita),
        ("incidenti", "incidenti", incidenti),
    ]
    fallite = []
    for fonte, tabella, leggi in passi:
        try:
            righe, punto = leggi(dest.punto(fonte))
            dest.scrivi(fonte, tabella, righe, punto, adesso)
            logger.info(
                "Fonte copiata",
                extra={"event": "monitoraggio.fonte", "stage": fonte, "records_count": len(righe)},
            )
        except Exception as exc:
            fallite.append(fonte)
            logger.exception(
                "Copia della fonte fallita",
                extra={
                    "event": "monitoraggio.fonte",
                    "stage": fonte,
                    "error_type": type(exc).__name__,
                },
            )
            try:
                dest.errore(fonte, taglia(f"{type(exc).__name__}: {exc}"), adesso)
            except Exception:
                logger.warning("Errore non registrato in sincronizzazioni", exc_info=True)
    try:
        dest.pulisci(adesso - CONSERVAZIONE)
    except Exception:
        fallite.append("pulizia")
        logger.exception(
            "Pulizia fallita", extra={"event": "monitoraggio.fonte", "stage": "pulizia"}
        )
    return fallite
