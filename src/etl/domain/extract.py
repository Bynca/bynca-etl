from datetime import date

from etl.contracts import ExtractCommand, RawItem


class TransientExtractError(RuntimeError):
    """Errore temporaneo di raccolta (es. rate limit o risposta momentanea)."""


def extract_items(cmd: ExtractCommand) -> list[RawItem]:
    if cmd.simulate_transient_error and cmd.attempt == 1:
        raise TransientExtractError(f"Errore temporaneo simulato su job {cmd.job_id}")

    sample_date = date(2026, 12, 4)
    items: list[RawItem] = []
    for idx, ticker in enumerate(cmd.tickers):
        clean_ticker = ticker.strip().upper()
        items.append(
            RawItem(
                source="borsa-egm-fixture",
                ticker=clean_ticker,
                published_at=sample_date,
                raw_title=f"  {clean_ticker} - Approvazione dati periodici  ",
                raw_code="2.2" if idx % 2 == 0 else "1.1",
            )
        )
        if idx == 0:
            items.append(
                RawItem(
                    source="borsa-egm-fixture",
                    ticker=clean_ticker,
                    published_at=sample_date,
                    raw_title=f"{clean_ticker} - approvazione dati periodici",
                    raw_code="2.2",
                )
            )
    return items
