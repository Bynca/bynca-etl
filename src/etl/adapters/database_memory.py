from etl.contracts import Collected


class DatabaseMemory:
    """Database in memoria per i test e l'avvio in locale."""

    def __init__(self) -> None:
        self.announcements: dict[str, str] = {}
        self.prices: dict[tuple, str] = {}
        self.companies: dict[str, dict] = {}  # ticker -> {valido dal: capitale}

    def save(self, data: Collected) -> int:
        before = self._rows()
        for a in data.announcements:
            self.announcements.setdefault(a.dedup_key, data.run_key)
        for p in data.prices:
            self.prices.setdefault((p.ticker, p.slot), data.run_key)
        for c in data.companies:
            history = self.companies.setdefault(c.ticker, {})
            earlier = [since for since in history if since <= data.slot]
            if not earlier or history[max(earlier)] != c.capital:
                history[data.slot] = c.capital
        return self._rows() - before

    def _rows(self) -> int:
        history = sum(len(h) for h in self.companies.values())
        return len(self.announcements) + len(self.prices) + history
