from etl.contracts import Collected


class DatabaseMemory:
    """Database in memoria per i test e l'avvio in locale."""

    def __init__(self) -> None:
        self.announcements: dict[str, str] = {}
        self.prices: dict[tuple, str] = {}

    def save(self, data: Collected) -> int:
        before = len(self.announcements) + len(self.prices)
        for a in data.announcements:
            self.announcements.setdefault(a.dedup_key, data.run_key)
        for p in data.prices:
            self.prices.setdefault((p.ticker, p.slot), data.run_key)
        return len(self.announcements) + len(self.prices) - before
