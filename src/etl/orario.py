"""L'unico punto che sa che ora è in Italia.

Regola: si salva in UTC, si ragiona e si mostra in ora italiana. In UTC ogni istante è unico; in
ora italiana, al cambio dell'ora di ottobre, le 2:30 di notte capitano due volte.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

ITALIA = ZoneInfo("Europe/Rome")


def ora_italiana(istante: datetime) -> datetime:
    if istante.tzinfo is None:
        raise ValueError("serve un istante con il fuso orario")
    return istante.astimezone(ITALIA)
