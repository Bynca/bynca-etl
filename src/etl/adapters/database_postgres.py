import psycopg

from etl.contracts import Collected


class DatabasePostgres:
    """Scrive su Postgres le tabelle di db/prova.sql (#53)."""

    def __init__(self, url: str) -> None:
        self._url = url

    def save(self, data: Collected) -> int:
        """Righe nuove. Tutto o niente: una sola transazione. Le righe già presenti restano."""
        new = 0
        with psycopg.connect(self._url, connect_timeout=10) as conn, conn.cursor() as cur:
            for a in data.announcements:
                cur.execute(
                    "insert into prova.comunicati (dedup_key, ticker, published_at, title,"
                    " is_price_sensitive, source, run_key) values (%s, %s, %s, %s, %s, %s, %s)"
                    " on conflict do nothing",
                    (
                        a.dedup_key,
                        a.ticker,
                        a.published_at,
                        a.normalized_title,
                        a.is_price_sensitive,
                        a.source,
                        data.run_key,
                    ),
                )
                new += cur.rowcount
            for p in data.prices:
                cur.execute(
                    "insert into prova.prezzi (ticker, slot, prezzo, run_key)"
                    " values (%s, %s, %s, %s) on conflict do nothing",
                    (p.ticker, p.slot, p.price, data.run_key),
                )
                new += cur.rowcount
            for c in data.companies:
                # Una riga solo se il valore è diverso da quello che valeva in quel momento. Lo
                # storico si allunga e basta: un caricamento in ritardo finisce al suo posto.
                cur.execute(
                    "insert into prova.societa_storico (ticker, valido_dal, capitale, run_key)"
                    " select %(t)s, %(s)s, %(c)s, %(r)s where %(c)s is distinct from ("
                    "  select capitale from prova.societa_storico"
                    "  where ticker = %(t)s and valido_dal <= %(s)s"
                    "  order by valido_dal desc limit 1)"
                    " on conflict do nothing",
                    {"t": c.ticker, "s": data.slot, "c": c.capital, "r": data.run_key},
                )
                new += cur.rowcount
        return new
