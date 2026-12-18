"""Le fonti su GCP, in sola lettura: cronistoria, Firestore `runs`, Monitoring (ADR 0006)."""

import math
from datetime import UTC, datetime
from typing import Any

import google.auth
from google.auth.transport.requests import AuthorizedSession
from google.cloud import firestore

from etl.monitoraggio.copia import Riga, taglia

LOGGING = "https://logging.googleapis.com/v2"
MONITORING = "https://monitoring.googleapis.com"
TIMEOUT = 60


def _istante(testo: str | None) -> datetime | None:
    return datetime.fromisoformat(testo) if testo else None


def _numero(valore: Any) -> float | None:
    if valore is None:
        return None
    numero = float(valore)
    return None if math.isnan(numero) or math.isinf(numero) else numero


class FontiGcp:
    def __init__(
        self,
        project: str,
        cronistoria: str,
        flussi: dict[str, dict[str, str]],
        costi: dict[str, str],
        misure: dict[str, str],
        runbook: dict[str, str],
    ) -> None:
        credenziali, _ = google.auth.default(
            scopes=[
                "https://www.googleapis.com/auth/cloud-platform.read-only",  # Logging, Firestore
                # Monitoring non accetta cloud-platform.read-only: senza questo risponde 403
                "https://www.googleapis.com/auth/monitoring.read",
            ]
        )
        self._http = AuthorizedSession(credenziali)
        self._firestore = firestore.Client(project=project)
        self._project = project
        self._cronistoria = cronistoria  # projects/<p>/locations/<r>/buckets/<b>/views/_AllLogs
        self._flussi, self._costi, self._misure, self._runbook = flussi, costi, misure, runbook

    def _get(self, url: str, **params) -> dict:
        risposta = self._http.get(url, params=params, timeout=TIMEOUT)
        risposta.raise_for_status()
        return risposta.json()

    def eventi(self, dal: datetime) -> list[Riga]:
        corpo = {
            "resourceNames": [self._cronistoria],
            "filter": f'timestamp >= "{dal.isoformat()}" AND jsonPayload.event=~"^run\\."',
            "orderBy": "timestamp asc",
            "pageSize": 1000,
        }
        righe = []
        while True:
            risposta = self._http.post(f"{LOGGING}/entries:list", json=corpo, timeout=TIMEOUT)
            risposta.raise_for_status()
            pagina = risposta.json()
            for e in pagina.get("entries", []):
                p = e.get("jsonPayload", {})
                righe.append(
                    {
                        "insert_id": e["insertId"],
                        "ora": _istante(e["timestamp"]),
                        "run_key": p.get("run_key"),
                        "flusso": p.get("flow"),
                        "evento": p["event"],
                        "tentativo": p.get("attempt"),
                        "durata_ms": p.get("duration_ms"),
                        "error_type": p.get("error_type"),
                        "motivo": taglia(p.get("reason")),
                        "origine": p.get("origine"),
                        "comando": p.get("comando"),
                        "versione_collettore": p.get("versione_collettore"),
                    }
                )
            if not pagina.get("nextPageToken"):
                return righe
            corpo["pageToken"] = pagina["nextPageToken"]

    def run(self, run_keys: list[str]) -> list[Riga]:
        runs = self._firestore.collection("runs")
        righe = []
        for snap in self._firestore.get_all([runs.document(k) for k in run_keys]):
            if not snap.exists:
                continue
            d = snap.to_dict()
            righe.append(
                {
                    "run_key": d["run_key"],
                    "flusso": d["flow"],
                    "slot": d["slot"],
                    "stato": d["status"],
                    "tentativi": d.get("attempts", 0),
                    "in_coda": d["queued_at"],
                    "iniziata": d.get("started_at"),
                    "finita": d.get("finished_at"),
                    "durata_ms": d.get("duration_ms"),
                    "ultimo_errore": taglia(d.get("error") or d.get("reason")),
                }
            )
        return righe

    def flussi(self) -> dict[str, dict[str, str]]:
        return self._flussi

    def _promql(self, percorso: str, **params) -> list[dict]:
        url = (
            f"{MONITORING}/v1/projects/{self._project}/location/global/prometheus/api/v1/{percorso}"
        )
        return self._get(url, **params)["data"]["result"]

    def costi(self, adesso: datetime) -> dict[str, float]:
        euro = {}
        for voce, formula in self._costi.items():
            serie = self._promql(
                "query", query=f"sum({formula}) or vector(0)", time=adesso.timestamp()
            )
            valore = _numero(serie[0]["value"][1]) if serie else None
            if valore is not None:
                euro[voce] = round(valore, 4)
        return euro

    def stabilita(self, dal: datetime, al: datetime) -> list[Riga]:
        """Un valore per ora: la finestra [1h] che finisce a t è l'ora che comincia a t-1h."""
        righe = []
        for misura, formula in self._misure.items():
            for serie in self._promql(
                "query_range",
                query=formula,
                start=dal.timestamp() + 3600,
                end=al.timestamp(),
                step=3600,
            ):
                for t, valore in serie["values"]:
                    if (numero := _numero(valore)) is not None:
                        ora = datetime.fromtimestamp(float(t) - 3600, dal.tzinfo)
                        righe.append({"ora": ora, "misura": misura, "valore": numero})
        return righe

    def incidenti(self, dal: datetime) -> list[Riga]:
        """Gli aperti più i chiusi da `dal`: c'è anche un alert aperto e chiuso fra due giri."""
        righe = {}
        dal_z = f"{dal.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}"  # l'API vuole la Z, non +00:00
        for filtro in ('state = "OPEN"', f'close_time >= "{dal_z}"'):
            params: dict[str, Any] = {"filter": filtro, "pageSize": 1000}
            while True:
                pagina = self._get(f"{MONITORING}/v3/projects/{self._project}/alerts", **params)
                for a in pagina.get("alerts", []):
                    nome = a["policy"].get("displayName", "")
                    righe[a["name"]] = {
                        "id": a["name"].rsplit("/", 1)[-1],
                        "alert": nome,
                        "gravita": a["policy"].get("severity"),
                        "aperto": _istante(a.get("openTime")),
                        "chiuso": _istante(a.get("closeTime")),
                        "stato": a["state"],
                        "runbook": self._runbook.get(nome),
                    }
                if not pagina.get("nextPageToken"):
                    break
                params["pageToken"] = pagina["nextPageToken"]
        return list(righe.values())
