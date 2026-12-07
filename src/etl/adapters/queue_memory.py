from collections import defaultdict, deque


class InMemoryQueue:
    """Coda in memoria per test e sviluppo locale rapido con supporto a DLQ."""

    def __init__(self) -> None:
        self._topics: dict[str, deque[tuple[str, dict]]] = defaultdict(deque)
        self._dlq: list[tuple[str, str, dict]] = []

    def publish(self, topic: str, payload: dict, idempotency_key: str) -> None:
        self._topics[topic].append((idempotency_key, payload))

    def consume(self, topic: str, timeout_s: float = 0.1) -> tuple[str, dict] | None:
        q = self._topics[topic]
        if not q:
            return None
        return q.popleft()

    def push_dlq(self, topic: str, idempotency_key: str, payload: dict) -> None:
        self._dlq.append((topic, idempotency_key, payload))

    @property
    def dlq_items(self) -> list[tuple[str, str, dict]]:
        return list(self._dlq)
