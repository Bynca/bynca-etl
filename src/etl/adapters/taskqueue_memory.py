from collections.abc import Callable
from typing import Any

from etl.runs.models import TaskPayload


class InMemoryTaskQueue:
    """Coda dei task in memoria.

    Senza `handler` conserva i task (test). Con `handler` li esegue subito, nello stesso
    processo: è la modalità `inline` per l'avvio in locale.
    """

    def __init__(self, handler: Callable[[TaskPayload], Any] | None = None) -> None:
        self.tasks: list[TaskPayload] = []
        self.handler = handler

    def enqueue(self, payload: TaskPayload, target_base_url: str | None = None) -> None:
        self.tasks.append(payload)
        if self.handler is not None:
            self.handler(payload)
