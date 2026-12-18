"""Copia del monitoraggio su Supabase (ADR 0006, #84), con un Supabase finto in memoria."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from etl.monitoraggio.copia import TESTO_MAX, giro
from etl.monitoraggio.destinazione import DestinazioneMemoria
from etl.monitoraggio.gcp import FontiGcp

ADESSO = datetime(2026, 12, 13, 10, 5, tzinfo=UTC)


def evento(n: int, minuti_fa: int, run_key: str = "prezzi-1") -> dict:
    return {
        "insert_id": f"id-{n}",
        "ora": ADESSO - timedelta(minutes=minuti_fa),
        "run_key": run_key,
        "flusso": "prezzi",
        "evento": "run.started",
        "tentativo": 1,
        "durata_ms": None,
        "error_type": None,
        "motivo": None,
    }


class FontiFinte:
    def __init__(self) -> None:
        self.log: list[dict] = []
        self.chieste: list[list[str]] = []
        self.attivi = {"prezzi": {"orario": "*/15 9-17 * * 1-5", "quando": "ogni 15 minuti"}}

    def eventi(self, dal):
        return [e for e in self.log if e["ora"] >= dal]

    def run(self, run_keys):
        self.chieste.append(run_keys)
        return [{"run_key": k, "flusso": "prezzi", "stato": "completed"} for k in run_keys]

    def flussi(self):
        return self.attivi

    def costi(self, adesso):
        return {"Modelli Gemini": 0.12}

    def stabilita(self, dal, al):
        return [{"ora": datetime(2026, 12, 13, 9, tzinfo=UTC), "misura": "5xx", "valore": 0.0}]

    def incidenti(self, dal):
        return [{"id": "0.abc", "alert": "EGM Mini ETL · Run fallita", "stato": "OPEN"}]


def conta(dest: DestinazioneMemoria) -> dict[str, int]:
    return {t: len(righe) for t, righe in dest.tabelle.items()}


def test_un_giro_ripetuto_non_duplica_righe():
    fonti, dest = FontiFinte(), DestinazioneMemoria()
    fonti.log = [evento(1, 30), evento(2, 20, "comunicati-1")]

    assert giro(fonti, dest, ADESSO) == []
    prima = conta(dest)
    assert giro(fonti, dest, ADESSO) == []

    assert conta(dest) == prima
    assert prima["eventi"] == 2 and prima["run"] == 2
    assert (
        dest.tabelle["costi_giorno"][(date(2026, 12, 13), "Modelli Gemini")]["euro_30_giorni"]
        == 0.12
    )
    assert dest.punto("eventi") == ADESSO - timedelta(minutes=20)
    assert all(s["ultimo_errore"] is None for s in dest.sincronizzazioni.values())


def test_eventi_gia_copiati_non_si_riscrivono():
    fonti, dest = FontiFinte(), DestinazioneMemoria()
    fonti.log = [evento(1, 30)]
    giro(fonti, dest, ADESSO)
    fonti.log = [{**evento(1, 30), "evento": "cambiato"}]

    giro(fonti, dest, ADESSO)

    assert dest.tabelle["eventi"][("id-1",)]["evento"] == "run.started"


def test_un_giro_fallito_lo_recupera_il_successivo():
    fonti, dest = FontiFinte(), DestinazioneMemoria()
    fonti.log = [evento(1, 60)]
    giro(fonti, dest, ADESSO - timedelta(minutes=50))

    # Supabase giù per due giri: nel frattempo arrivano eventi nuovi
    dest.guasto = True
    fonti.log += [evento(2, 35, "prezzi-2"), evento(3, 25, "prezzi-3")]
    assert "eventi" in giro(fonti, dest, ADESSO - timedelta(minutes=30))
    assert "run" in giro(fonti, dest, ADESSO - timedelta(minutes=20))

    dest.guasto = False
    assert giro(fonti, dest, ADESSO) == []

    assert set(dest.tabelle["eventi"]) == {("id-1",), ("id-2",), ("id-3",)}
    assert set(dest.tabelle["run"]) == {("prezzi-1",), ("prezzi-2",), ("prezzi-3",)}


def test_un_errore_resta_scritto_e_si_cancella_al_giro_buono():
    class Rotte(FontiFinte):
        def costi(self, adesso):
            raise RuntimeError("x" * 1000)

    dest = DestinazioneMemoria()
    assert giro(Rotte(), dest, ADESSO) == ["costi"]
    assert len(dest.sincronizzazioni["costi"]["ultimo_errore"]) == TESTO_MAX
    assert dest.sincronizzazioni["eventi"]["ultimo_errore"] is None  # le altre fonti vanno avanti

    giro(FontiFinte(), dest, ADESSO)
    assert dest.sincronizzazioni["costi"]["ultimo_errore"] is None


def test_si_chiedono_a_firestore_solo_le_run_con_eventi_nuovi():
    fonti, dest = FontiFinte(), DestinazioneMemoria()
    fonti.log = [evento(1, 15, "vecchia")]
    giro(fonti, dest, ADESSO - timedelta(minutes=10))
    fonti.log.append(evento(2, 5, "nuova"))  # il margine rilegge anche "vecchia" dai log

    giro(fonti, dest, ADESSO)

    assert fonti.chieste[-1] == ["nuova"]


def test_un_flusso_tolto_da_terraform_resta_ma_spento():
    fonti, dest = FontiFinte(), DestinazioneMemoria()
    fonti.attivi = {**fonti.attivi, "vecchio": {"orario": "0 6 * * *", "quando": "alle 6"}}
    giro(fonti, dest, ADESSO)
    del fonti.attivi["vecchio"]

    giro(fonti, dest, ADESSO)

    vecchio = dest.tabelle["flussi"][("vecchio",)]
    assert vecchio["attivo"] is False and vecchio["orario"] == "0 6 * * *"
    assert dest.tabelle["flussi"][("prezzi",)]["attivo"] is True


class Risposta:
    def __init__(self, dati):
        self._dati = dati

    def raise_for_status(self):
        pass

    def json(self):
        return self._dati


class HttpFinto:
    def __init__(self, pagine):
        self.pagine, self.corpi = list(pagine), []

    def post(self, url, json, timeout):
        self.corpi.append(dict(json))
        return Risposta(self.pagine.pop(0))

    def get(self, url, params, timeout):
        self.corpi.append(dict(params))
        return Risposta(self.pagine.pop(0))


def fonti_con(http) -> FontiGcp:
    fonti = object.__new__(FontiGcp)  # niente credenziali: si prova solo la lettura delle risposte
    fonti._http, fonti._project, fonti._cronistoria, fonti._runbook = http, "p", "vista", {}
    return fonti


def test_dai_log_escono_solo_i_campi_previsti_con_il_motivo_tagliato():
    voce = {
        "insertId": "a",
        "timestamp": "2026-12-13T10:00:00.123456789Z",
        "jsonPayload": {
            "event": "run.failed",
            "run_key": "prezzi-1",
            "flow": "prezzi",
            "origine": "etl",
            "comando": "prezzi",
            "versione_collettore": "0.1.0",
            "error": "testo integrale",
            "exception": "Traceback ...",
            "reason": "r" * 500,
        },
    }
    http = HttpFinto(
        [{"entries": [voce], "nextPageToken": "t"}, {"entries": [{**voce, "insertId": "b"}]}]
    )

    righe = fonti_con(http).eventi(ADESSO)

    assert [r["insert_id"] for r in righe] == ["a", "b"]
    assert http.corpi[1]["pageToken"] == "t"
    assert righe[0]["ora"] == datetime(2026, 12, 13, 10, 0, 0, 123456, tzinfo=UTC)
    assert len(righe[0]["motivo"]) == TESTO_MAX
    assert (righe[0]["origine"], righe[0]["comando"]) == ("etl", "prezzi")
    assert righe[0]["versione_collettore"] == "0.1.0"
    assert "testo integrale" not in str(righe) and "Traceback" not in str(righe)


def test_un_incidente_aperto_e_chiuso_fra_due_giri_si_vede_una_volta():
    alert = {
        "name": "projects/p/alerts/0.x",
        "state": "CLOSED",
        "openTime": "2026-12-13T09:58:00Z",
        "closeTime": "2026-12-13T10:01:00Z",
        "policy": {"displayName": "EGM Mini ETL · Run fallita", "severity": "ERROR"},
    }
    http = HttpFinto([{"alerts": [{**alert, "state": "OPEN"}]}, {"alerts": [alert]}])

    righe = fonti_con(http).incidenti(ADESSO)

    assert [(r["id"], r["stato"]) for r in righe] == [("0.x", "CLOSED")]


def test_le_run_non_dipendono_dalla_copia():
    src = Path(__file__).parents[1] / "src/etl"
    fuori = [
        p for p in src.rglob("*.py") if "monitoraggio" not in p.parts and p.name != "config.py"
    ]
    assert fuori and not [p for p in fuori if "monitoraggio" in p.read_text()]
