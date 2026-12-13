"""Dove scrive la copia: lo schema `monitoraggio` su Supabase, o un finto in memoria per i test."""

import copy
from datetime import datetime

import psycopg
from psycopg import sql

from etl.monitoraggio.copia import CHIAVI, SOLO_AGGIUNTE, Riga


class DestinazioneMemoria:
    """Stesse regole del database: chiavi, solo aggiunte su `eventi`, tutto o niente per fonte."""

    def __init__(self) -> None:
        self.tabelle: dict[str, dict[tuple, Riga]] = {t: {} for t in CHIAVI}
        self.sincronizzazioni: dict[str, Riga] = {}
        self.guasto = False  # True: ogni scrittura fallisce, come un Supabase giù

    def punto(self, fonte: str) -> datetime | None:
        return self.sincronizzazioni.get(fonte, {}).get("punto")

    def chiavi(self, tabella: str) -> set[tuple]:
        return set(self.tabelle[tabella])

    def run_key_copiate_dopo(self, punto: datetime | None) -> list[str]:
        eventi = self.tabelle["eventi"].values()
        return sorted(
            {
                r["run_key"]
                for r in eventi
                if r["run_key"] and (punto is None or r["copiato"] > punto)
            }
        )

    def scrivi(self, fonte, tabella, righe, punto, adesso) -> None:
        if self.guasto:
            raise ConnectionError("Supabase non risponde")
        nuova = copy.deepcopy(self.tabelle[tabella])
        for riga in righe:
            chiave = tuple(riga[c] for c in CHIAVI[tabella])
            if chiave in nuova and tabella in SOLO_AGGIUNTE:
                continue
            nuova[chiave] = {**nuova.get(chiave, {}), **riga}
        self.tabelle[tabella] = nuova
        self.sincronizzazioni[fonte] = {
            "punto": punto,
            "ultimo_giro_riuscito": adesso,
            "ultimo_errore": None,
        }

    def errore(self, fonte, messaggio, adesso) -> None:
        if self.guasto:
            raise ConnectionError("Supabase non risponde")
        stato = self.sincronizzazioni.setdefault(fonte, {"punto": None})
        stato.update(ultimo_errore=messaggio, errore_alle=adesso)

    def pulisci(self, prima: datetime) -> None:
        self.tabelle["eventi"] = {
            k: r for k, r in self.tabelle["eventi"].items() if r["ora"] >= prima
        }


class DestinazionePostgres:
    """Una connessione per giro; ogni fonte è una transazione, col suo punto."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn  # autocommit=True: le transazioni le apre scrivi()

    def _uno(self, query, params=()):
        return self._conn.execute(query, params).fetchone()

    def punto(self, fonte: str) -> datetime | None:
        riga = self._uno(
            "select punto from monitoraggio.sincronizzazioni where fonte = %s", (fonte,)
        )
        return riga[0] if riga else None

    def chiavi(self, tabella: str) -> set[tuple]:
        colonne = sql.SQL(", ").join(map(sql.Identifier, CHIAVI[tabella]))
        query = sql.SQL("select {} from monitoraggio.{}").format(colonne, sql.Identifier(tabella))
        return {tuple(r) for r in self._conn.execute(query).fetchall()}

    def run_key_copiate_dopo(self, punto: datetime | None) -> list[str]:
        righe = self._conn.execute(
            "select distinct run_key from monitoraggio.eventi where run_key is not null"
            " and (%(punto)s::timestamptz is null or copiato > %(punto)s) order by 1",
            {"punto": punto},
        ).fetchall()
        return [r[0] for r in righe]

    def scrivi(self, fonte, tabella, righe, punto, adesso) -> None:
        chiave = CHIAVI[tabella]
        with self._conn.transaction(), self._conn.cursor() as cur:
            gruppi: dict[tuple, list[Riga]] = {}
            for riga in righe:  # le righe di un flusso tolto hanno meno colonne
                gruppi.setdefault(tuple(riga), []).append(riga)
            for colonne, gruppo in gruppi.items():
                altre = [c for c in colonne if c not in chiave]
                if tabella in SOLO_AGGIUNTE or not altre:
                    conflitto = sql.SQL("do nothing")
                else:
                    conflitto = sql.SQL("do update set {}").format(
                        sql.SQL(", ").join(
                            sql.SQL("{0} = excluded.{0}").format(sql.Identifier(c)) for c in altre
                        )
                    )
                query = sql.SQL(
                    "insert into monitoraggio.{t} ({c}) values ({v}) on conflict ({k}) {u}"
                ).format(
                    t=sql.Identifier(tabella),
                    c=sql.SQL(", ").join(map(sql.Identifier, colonne)),
                    v=sql.SQL(", ").join(sql.Placeholder(c) for c in colonne),
                    k=sql.SQL(", ").join(map(sql.Identifier, chiave)),
                    u=conflitto,
                )
                cur.executemany(query, gruppo)
            cur.execute(
                "insert into monitoraggio.sincronizzazioni (fonte, punto, ultimo_giro_riuscito)"
                " values (%s, %s, %s) on conflict (fonte) do update set punto = excluded.punto,"
                " ultimo_giro_riuscito = excluded.ultimo_giro_riuscito, ultimo_errore = null",
                (fonte, punto, adesso),
            )

    def errore(self, fonte, messaggio, adesso) -> None:
        with self._conn.transaction():
            self._conn.execute(
                "insert into monitoraggio.sincronizzazioni (fonte, ultimo_errore, errore_alle)"
                " values (%s, %s, %s) on conflict (fonte) do update set"
                " ultimo_errore = excluded.ultimo_errore, errore_alle = excluded.errore_alle",
                (fonte, messaggio, adesso),
            )

    def pulisci(self, prima: datetime) -> None:
        with self._conn.transaction():
            self._conn.execute("delete from monitoraggio.eventi where ora < %s", (prima,))
            self._conn.execute("delete from monitoraggio.run where in_coda < %s", (prima,))
            self._conn.execute("delete from monitoraggio.costi_giorno where giorno < %s", (prima,))
            self._conn.execute("delete from monitoraggio.stabilita_ora where ora < %s", (prima,))
            self._conn.execute(
                "delete from monitoraggio.incidenti where stato = 'CLOSED' and chiuso < %s",
                (prima,),
            )
