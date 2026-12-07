import hashlib
import re

from etl.contracts import RawItem, TransformedRecord


def normalize_title(title: str) -> str:
    return re.sub(r"\s+", " ", title.strip().lower())


def is_price_sensitive(raw_code: str | None) -> bool:
    return (raw_code or "").strip() == "2.2"


def build_dedup_key(ticker: str, published_at_iso: str, normalized_title: str) -> str:
    raw = f"{ticker}|{published_at_iso}|{normalized_title}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def transform_items(items: list[RawItem]) -> list[TransformedRecord]:
    seen_keys: set[str] = set()
    output: list[TransformedRecord] = []

    for item in items:
        ticker = item.ticker.strip().upper()
        norm_title = normalize_title(item.raw_title)
        dedup_key = build_dedup_key(ticker, item.published_at.isoformat(), norm_title)

        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        output.append(
            TransformedRecord(
                dedup_key=dedup_key,
                ticker=ticker,
                published_at=item.published_at,
                normalized_title=norm_title,
                is_price_sensitive=is_price_sensitive(item.raw_code),
                source=item.source,
            )
        )

    return output
