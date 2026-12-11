"""Raccolta simulata (#53, #57): il crawler vero prenderà il posto di questo modulo."""

import random
from datetime import datetime
from decimal import Decimal

from etl.contracts import Collected, Company, ExtractCommand, Price, RawItem
from etl.domain.extract import extract_items
from etl.domain.transform import transform_items
from etl.orario import ora_italiana


def collect(run_key: str, cmd: ExtractCommand, topics: list[str]) -> Collected:
    """Solo gli argomenti chiesti. Stessa run, stessi dati: un ritentativo non li cambia."""
    slot = datetime.fromisoformat(run_key.split("@", 1)[1])
    data = Collected(run_key=run_key, slot=slot)
    if "comunicati" in topics:
        data.announcements = transform_items(_announcements(slot, cmd))
    if "prezzi" in topics:
        data.prices = [
            Price(ticker=t, slot=slot, price=Decimal(_number(t, slot, 900, 1100)) / 100)
            for t in cmd.tickers
        ]
    if "societa" in topics:
        # cambia di rado: tre valori possibili, uno al giorno
        day = ora_italiana(slot).date()
        data.companies = [
            Company(ticker=t, capital=Decimal(_number(t, day, 1, 3)) * 1_000_000)
            for t in cmd.tickers
        ]
    return data


def _announcements(slot: datetime, cmd: ExtractCommand) -> list[RawItem]:
    """Quasi sempre già visti, uno nuovo a ogni ora piena."""
    items = extract_items(cmd)
    qui = ora_italiana(slot)  # il giorno di un comunicato è quello italiano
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
    return items


def _number(ticker: str, when: object, low: int, high: int) -> int:
    return random.Random(f"{ticker}@{when}").randint(low, high)
