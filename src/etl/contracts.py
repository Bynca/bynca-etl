from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class JobCreateRequest(BaseModel):
    tickers: list[str] = Field(default_factory=lambda: ["EGM1", "EGM2", "EGM3"])
    simulate_transient_error: bool = False
    simulate_load_error: bool = False  # letto dal caricamento (#53)
    argomenti: list[Literal["prezzi", "comunicati", "societa"]] = ["prezzi", "comunicati"]


class ExtractCommand(BaseModel):
    job_id: str
    tickers: list[str]
    attempt: int = 1
    simulate_transient_error: bool = False


class RawItem(BaseModel):
    source: str
    ticker: str
    published_at: date
    raw_title: str
    raw_code: str | None = None


class TransformedRecord(BaseModel):
    dedup_key: str
    ticker: str
    published_at: date
    normalized_title: str
    is_price_sensitive: bool
    source: str


class Price(BaseModel):
    ticker: str
    slot: datetime
    price: Decimal


class Company(BaseModel):
    ticker: str
    capital: Decimal


class Collected(BaseModel):
    """Quello che la raccolta lascia nell'archivio e il caricamento scrive nel database (#53)."""

    run_key: str
    slot: datetime
    announcements: list[TransformedRecord] = []
    prices: list[Price] = []
    companies: list[Company] = []
