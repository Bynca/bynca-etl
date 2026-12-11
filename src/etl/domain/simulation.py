"""Raccolta simulata per la prova #53: il crawler vero prenderà il posto di questo modulo."""

import random
from datetime import datetime
from decimal import Decimal

from etl.contracts import Collected, ExtractCommand, Price, RawItem
from etl.domain.extract import extract_items
from etl.domain.transform import transform_items
from etl.orario import ora_italiana


def collect(run_key: str, cmd: ExtractCommand) -> Collected:
    """Comunicati quasi sempre già visti, uno nuovo a ogni ora piena, e un prezzo per ticker."""
    slot = datetime.fromisoformat(run_key.split("@", 1)[1])
    qui = ora_italiana(slot)  # il giorno di un comunicato è quello italiano
    items = extract_items(cmd)
    if slot.minute == 0 and cmd.tickers:
        items.append(
            RawItem(
                source="prova",
                ticker=cmd.tickers[0],
                published_at=qui.date(),
                raw_title=f"Comunicato delle {qui:%H:%M}",
                raw_code="1.1",
            )
        )
    prices = []
    for ticker in cmd.tickers:
        # stesso ticker e stesso slot, stesso prezzo: un ritentativo non cambia i dati
        cents = random.Random(f"{ticker}@{slot.isoformat()}").randint(900, 1100)
        prices.append(Price(ticker=ticker, slot=slot, price=Decimal(cents) / 100))
    return Collected(run_key=run_key, announcements=transform_items(items), prices=prices)
