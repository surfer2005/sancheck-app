"""Datenhaltung in SQLite: Fragensätze, Einstellungen, Sitzungen, Stimmen, Ergebnisse.

Datenschutz: Stimmen tragen nur eine zufällige Kennung des Handys, keine Namen. Beim Beenden einer
Sitzung werden die einzelnen Stimmen gelöscht; es bleiben nur die Zählungen je Antwort.
"""

import json
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

from . import logik

VORGABEN = {
    "ssid": "SANcheck",
    "kennwort": "",
    "kennwort_zeigen": "1",
    "port": "8080",
    "ip": "auto",
    "satz_id": "",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS einstellungen (schluessel TEXT PRIMARY KEY, wert TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS saetze (
  id INTEGER PRIMARY KEY, titel TEXT NOT NULL, erstellt TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fragen (
  id INTEGER PRIMARY KEY, satz_id INTEGER NOT NULL REFERENCES saetze(id) ON DELETE CASCADE,
  pos INTEGER NOT NULL, nr TEXT NOT NULL DEFAULT '', text TEXT NOT NULL,
  antworten TEXT NOT NULL, richtig TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_fragen_satz ON fragen(satz_id, pos);
CREATE TABLE IF NOT EXISTS sitzungen (
  id INTEGER PRIMARY KEY, satz_id INTEGER, titel TEXT NOT NULL, fragen TEXT NOT NULL,
  gestartet TEXT NOT NULL, beendet TEXT,
  phase TEXT NOT NULL DEFAULT 'frage', aktiv INTEGER NOT NULL DEFAULT 0,
  zeigen INTEGER NOT NULL DEFAULT 1, offen INTEGER NOT NULL DEFAULT 1, loesung INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS stimmen (
  sitzung_id INTEGER NOT NULL REFERENCES sitzungen(id) ON DELETE CASCADE,
  frage_idx INTEGER NOT NULL, kennung TEXT NOT NULL, auswahl TEXT NOT NULL, zeit TEXT NOT NULL,
  PRIMARY KEY (sitzung_id, frage_idx, kennung));
CREATE TABLE IF NOT EXISTS ergebnisse (
  sitzung_id INTEGER NOT NULL REFERENCES sitzungen(id) ON DELETE CASCADE,
  frage_idx INTEGER NOT NULL, n INTEGER NOT NULL, zaehlung TEXT NOT NULL, voll_richtig INTEGER NOT NULL,
  PRIMARY KEY (sitzung_id, frage_idx));
"""


def datenordner() -> Path:
    """~/Library/Application Support/SANcheck auf dem Mac, sonst ein passender Ordner im Benutzerverzeichnis."""
    if os.environ.get("SANCHECK_DATEN"):
        return Path(os.environ["SANCHECK_DATEN"])
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "SANcheck"
    if sys.platform.startswith("win"):
        return Path(os.environ.get("APPDATA", Path.home())) / "SANcheck"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "SANcheck"


def jetzt() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


class Fehler(Exception):
    """Fehler mit deutschem Text für die Oberfläche."""


class Speicher:
    def __init__(self, pfad=None):
        if pfad is None:
            ordner = datenordner()
            ordner.mkdir(parents=True, exist_ok=True)
            pfad = ordner / "sancheck.sqlite"
        self.pfad = str(pfad)
        self.sperre = threading.RLock()
        self.db = sqlite3.connect(self.pfad, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        if self.pfad != ":memory:":
            self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript(SCHEMA)
        self._startbestand()

    # ---------- Hilfen ----------
    def _q(self, sql, *args):
        with self.sperre:
            return self.db.execute(sql, args).fetchall()

    def _eins(self, sql, *args):
        with self.sperre:
            return self.db.execute(sql, args).fetchone()

    def _tx(self):
        return _Transaktion(self)

    def _startbestand(self):
        """Beim allerersten Start den Fragensatz „SANcheck · 1. Minute“ mit den 83 Fragen anlegen."""
        with self.sperre:
            if self._eins("SELECT 1 FROM einstellungen WHERE schluessel='startbestand'"):
                return
            datei = Path(__file__).with_name("fragen.json")
            if datei.exists():
                _, fragen, fehler = logik.fragen_aus_json(json.loads(datei.read_text("utf-8")))
                if not fehler:
                    sid = self.satz_anlegen("SANcheck · 1. Minute", fragen)
                    self._setzen("satz_id", str(sid))
            self._setzen("startbestand", "1")

    def _setzen(self, k, w):
        with self.sperre:
            self.db.execute(
                "INSERT INTO einstellungen(schluessel, wert) VALUES (?, ?) "
                "ON CONFLICT(schluessel) DO UPDATE SET wert = excluded.wert", (k, str(w)))

    # ---------- Einstellungen ----------
    def einstellungen(self) -> dict:
        werte = dict(VORGABEN)
        for r in self._q("SELECT schluessel, wert FROM einstellungen"):
            werte[r["schluessel"]] = r["wert"]
        return {
            "ssid": werte["ssid"],
            "kennwort": werte["kennwort"],
            "kennwort_zeigen": werte["kennwort_zeigen"] == "1",
            "port": int(werte["port"]),
            "ip": werte["ip"],
            "satz_id": int(werte["satz_id"]) if werte["satz_id"] else None,
        }

    def einstellungen_setzen(self, neu: dict) -> dict:
        alt = self.einstellungen()
        ssid = str(neu.get("ssid", alt["ssid"])).strip()
        kennwort = str(neu.get("kennwort", alt["kennwort"]))
        port = neu.get("port", alt["port"])
        for fehler in (logik.ssid_fehler(ssid), logik.kennwort_fehler(kennwort), logik.port_fehler(port)):
            if fehler:
                raise Fehler(fehler)
        ip = str(neu.get("ip", alt["ip"]) or "auto").strip()
        with self.sperre:
            self._setzen("ssid", ssid)
            self._setzen("kennwort", kennwort)
            self._setzen("kennwort_zeigen", "1" if neu.get("kennwort_zeigen", alt["kennwort_zeigen"]) else "0")
            self._setzen("port", str(int(port)))
            self._setzen("ip", ip)
            if "satz_id" in neu and neu["satz_id"]:
                self.satz(int(neu["satz_id"]))  # prüft, ob es ihn gibt
                self._setzen("satz_id", str(int(neu["satz_id"])))
        return self.einstellungen()

    # ---------- Fragensätze ----------
    def saetze(self):
        return [dict(r) for r in self._q(
            "SELECT s.id, s.titel, s.erstellt, (SELECT COUNT(*) FROM fragen f WHERE f.satz_id = s.id) AS anzahl "
            "FROM saetze s ORDER BY s.titel COLLATE NOCASE, s.id")]

    def satz(self, satz_id: int) -> dict:
        r = self._eins("SELECT id, titel, erstellt FROM saetze WHERE id = ?", satz_id)
        if not r:
            raise Fehler("Diesen Fragensatz gibt es nicht.")
        satz = dict(r)
        satz["fragen"] = [self._frage(f) for f in self._q(
            "SELECT * FROM fragen WHERE satz_id = ? ORDER BY pos, id", satz_id)]
        return satz

    @staticmethod
    def _frage(r) -> dict:
        return {"id": r["id"], "nr": r["nr"], "text": r["text"],
                "antworten": json.loads(r["antworten"]), "richtig": json.loads(r["richtig"])}

    def satz_anlegen(self, titel: str, fragen=None) -> int:
        titel = (titel or "").strip()
        if not titel:
            raise Fehler("Bitte einen Namen für den Fragensatz eingeben.")
        with self._tx():
            cur = self.db.execute("INSERT INTO saetze(titel, erstellt) VALUES (?, ?)", (titel, jetzt()))
            sid = cur.lastrowid
            for pos, f in enumerate(fragen or []):
                self.db.execute(
                    "INSERT INTO fragen(satz_id, pos, nr, text, antworten, richtig) VALUES (?, ?, ?, ?, ?, ?)",
                    (sid, pos, f.get("nr", ""), f["text"], json.dumps(f["antworten"], ensure_ascii=False),
                     json.dumps(f["richtig"])))
        return sid

    def satz_umbenennen(self, satz_id: int, titel: str):
        titel = (titel or "").strip()
        if not titel:
            raise Fehler("Bitte einen Namen für den Fragensatz eingeben.")
        self.satz(satz_id)
        self._q("UPDATE saetze SET titel = ? WHERE id = ?", titel, satz_id)

    def satz_loeschen(self, satz_id: int):
        self.satz(satz_id)
        with self._tx():
            self.db.execute("DELETE FROM saetze WHERE id = ?", (satz_id,))
            if self.einstellungen()["satz_id"] == satz_id:
                self.db.execute("DELETE FROM einstellungen WHERE schluessel = 'satz_id'")

    def frage_speichern(self, satz_id: int, frage: dict, frage_id=None) -> int:
        self.satz(satz_id)
        sauber, fehler = logik.frage_pruefen(frage)
        if fehler:
            raise Fehler(fehler)
        aw = json.dumps(sauber["antworten"], ensure_ascii=False)
        ri = json.dumps(sauber["richtig"])
        with self._tx():
            if frage_id:
                cur = self.db.execute(
                    "UPDATE fragen SET nr = ?, text = ?, antworten = ?, richtig = ? WHERE id = ? AND satz_id = ?",
                    (sauber["nr"], sauber["text"], aw, ri, frage_id, satz_id))
                if not cur.rowcount:
                    raise Fehler("Diese Frage gibt es nicht.")
                return int(frage_id)
            pos = self.db.execute("SELECT COALESCE(MAX(pos), -1) + 1 FROM fragen WHERE satz_id = ?",
                                  (satz_id,)).fetchone()[0]
            cur = self.db.execute(
                "INSERT INTO fragen(satz_id, pos, nr, text, antworten, richtig) VALUES (?, ?, ?, ?, ?, ?)",
                (satz_id, pos, sauber["nr"], sauber["text"], aw, ri))
            return cur.lastrowid

    def frage_loeschen(self, frage_id: int):
        self._q("DELETE FROM fragen WHERE id = ?", frage_id)

    def frage_verschieben(self, frage_id: int, richtung: int):
        """richtung −1 = nach oben, +1 = nach unten."""
        r = self._eins("SELECT satz_id FROM fragen WHERE id = ?", frage_id)
        if not r:
            raise Fehler("Diese Frage gibt es nicht.")
        with self._tx():
            ids = [x[0] for x in self.db.execute(
                "SELECT id FROM fragen WHERE satz_id = ? ORDER BY pos, id", (r["satz_id"],)).fetchall()]
            i = ids.index(frage_id)
            j = i + (1 if richtung > 0 else -1)
            if 0 <= j < len(ids):
                ids[i], ids[j] = ids[j], ids[i]
            for pos, fid in enumerate(ids):
                self.db.execute("UPDATE fragen SET pos = ? WHERE id = ?", (pos, fid))

    def satz_export(self, satz_id: int) -> dict:
        s = self.satz(satz_id)
        return {"titel": s["titel"], "fragen": [
            {"nr": f["nr"], "text": f["text"], "antworten": f["antworten"], "richtig": f["richtig"]}
            for f in s["fragen"]]}

    def satz_import(self, daten, titel=None) -> int:
        t, fragen, fehler = logik.fragen_aus_json(daten)
        if fehler:
            raise Fehler(fehler)
        return self.satz_anlegen(titel or t or "Importierte Fragen", fragen)

    # ---------- Sitzungen ----------
    def laufende_sitzung(self):
        r = self._eins("SELECT * FROM sitzungen WHERE beendet IS NULL ORDER BY id DESC LIMIT 1")
        return self._sitzung(r) if r else None

    @staticmethod
    def _sitzung(r) -> dict:
        s = dict(r)
        s["fragen"] = json.loads(s["fragen"])
        for k in ("zeigen", "offen", "loesung"):
            s[k] = bool(s[k])
        return s

    def sitzung(self, sitzung_id: int) -> dict:
        r = self._eins("SELECT * FROM sitzungen WHERE id = ?", sitzung_id)
        if not r:
            raise Fehler("Diese Umfrage gibt es nicht.")
        return self._sitzung(r)

    def sitzung_starten(self, satz_id: int) -> dict:
        """Neue Umfrage mit einer Kopie der Fragen (spätere Änderungen am Satz verfälschen das Ergebnis nicht)."""
        satz = self.satz(satz_id)
        if not satz["fragen"]:
            raise Fehler("Der Fragensatz enthält noch keine Fragen.")
        fragen = [{"nr": f["nr"], "text": f["text"], "antworten": f["antworten"], "richtig": f["richtig"]}
                  for f in satz["fragen"]]
        with self._tx():
            laufend = self.db.execute("SELECT id FROM sitzungen WHERE beendet IS NULL").fetchall()
            for r in laufend:
                self._beenden_intern(r[0])
            cur = self.db.execute(
                "INSERT INTO sitzungen(satz_id, titel, fragen, gestartet) VALUES (?, ?, ?, ?)",
                (satz_id, satz["titel"], json.dumps(fragen, ensure_ascii=False), jetzt()))
            self._setzen("satz_id", str(satz_id))
            sid = cur.lastrowid
        return self.sitzung(sid)

    def sitzung_setzen(self, sitzung_id: int, **felder) -> dict:
        erlaubt = {"aktiv", "zeigen", "offen", "loesung"}
        s = self.sitzung(sitzung_id)
        if s["beendet"]:
            raise Fehler("Diese Umfrage ist schon beendet.")
        teile, werte = [], []
        for k, v in felder.items():
            if k not in erlaubt:
                continue
            if k == "aktiv":
                v = int(v)
                if v < 0 or v >= len(s["fragen"]):
                    raise Fehler("Diese Frage gibt es nicht.")
            else:
                v = 1 if v else 0
            teile.append(f"{k} = ?")
            werte.append(v)
        if teile:
            self._q(f"UPDATE sitzungen SET {', '.join(teile)} WHERE id = ?", *werte, sitzung_id)
        return self.sitzung(sitzung_id)

    def stimme_abgeben(self, sitzung_id: int, frage_idx: int, kennung: str, auswahl) -> list:
        """Speichert die Antwort eines Handys. Gleiche Kennung + Frage überschreibt (eine Stimme je Handy)."""
        kennung = str(kennung or "").strip()
        if not (8 <= len(kennung) <= 64) or not all(c.isalnum() or c in "-_" for c in kennung):
            raise Fehler("Ungültige Kennung des Handys.")
        with self.sperre:
            s = self.laufende_sitzung()
            if not s or s["id"] != sitzung_id:
                raise Fehler("Diese Umfrage läuft nicht mehr.")
            if s["phase"] != "frage" or int(frage_idx) != s["aktiv"]:
                raise Fehler("Diese Frage wird gerade nicht gestellt.")
            if not s["offen"]:
                raise Fehler("Die Abstimmung ist geschlossen.")
            frage = s["fragen"][s["aktiv"]]
            sauber = logik.auswahl_bereinigen(auswahl, len(frage["antworten"]))
            if sauber is None:
                raise Fehler("Bitte mindestens eine Antwort ankreuzen.")
            self.db.execute(
                "INSERT INTO stimmen(sitzung_id, frage_idx, kennung, auswahl, zeit) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(sitzung_id, frage_idx, kennung) DO UPDATE SET auswahl = excluded.auswahl, zeit = excluded.zeit",
                (sitzung_id, s["aktiv"], kennung, json.dumps(sauber), jetzt()))
            return sauber

    def meine_stimme(self, sitzung_id: int, frage_idx: int, kennung: str):
        r = self._eins("SELECT auswahl FROM stimmen WHERE sitzung_id = ? AND frage_idx = ? AND kennung = ?",
                       sitzung_id, frage_idx, kennung)
        return json.loads(r["auswahl"]) if r else None

    def stimmen_frage(self, sitzung_id: int, frage_idx: int):
        return [json.loads(r["auswahl"]) for r in self._q(
            "SELECT auswahl FROM stimmen WHERE sitzung_id = ? AND frage_idx = ?", sitzung_id, frage_idx)]

    def anzahl_stimmen(self, sitzung_id: int) -> int:
        return self._eins("SELECT COUNT(*) FROM stimmen WHERE sitzung_id = ?", sitzung_id)[0]

    def kennungen(self, sitzung_id: int) -> int:
        return self._eins("SELECT COUNT(DISTINCT kennung) FROM stimmen WHERE sitzung_id = ?", sitzung_id)[0]

    def _beenden_intern(self, sitzung_id: int):
        r = self.db.execute("SELECT fragen FROM sitzungen WHERE id = ?", (sitzung_id,)).fetchone()
        fragen = json.loads(r[0])
        for idx, frage in enumerate(fragen):
            stimmen = [json.loads(x[0]) for x in self.db.execute(
                "SELECT auswahl FROM stimmen WHERE sitzung_id = ? AND frage_idx = ?", (sitzung_id, idx)).fetchall()]
            e = logik.ergebnis_frage(frage, stimmen)
            self.db.execute(
                "INSERT OR REPLACE INTO ergebnisse(sitzung_id, frage_idx, n, zaehlung, voll_richtig) VALUES (?, ?, ?, ?, ?)",
                (sitzung_id, idx, e["n"], json.dumps(e["zaehlung"]), e["voll_richtig"]))
        # Datenschutz: die einzelnen Stimmen (Kennung + Antwort) werden gelöscht
        self.db.execute("DELETE FROM stimmen WHERE sitzung_id = ?", (sitzung_id,))
        self.db.execute("UPDATE sitzungen SET beendet = ?, offen = 0 WHERE id = ?", (jetzt(), sitzung_id))

    def sitzung_beenden(self, sitzung_id: int) -> dict:
        s = self.sitzung(sitzung_id)
        if s["beendet"]:
            return self.auswertung(sitzung_id)
        with self._tx():
            self._beenden_intern(sitzung_id)
        return self.auswertung(sitzung_id)

    def ergebnisse(self, sitzung_id: int) -> list:
        """Ergebnis je Frage – bei laufender Umfrage live aus den Stimmen, sonst aus den gespeicherten Zählungen."""
        s = self.sitzung(sitzung_id)
        if not s["beendet"]:
            return [logik.ergebnis_frage(f, self.stimmen_frage(sitzung_id, i)) for i, f in enumerate(s["fragen"])]
        gespeichert = {r["frage_idx"]: r for r in self._q("SELECT * FROM ergebnisse WHERE sitzung_id = ?", sitzung_id)}
        aus = []
        for i, f in enumerate(s["fragen"]):
            r = gespeichert.get(i)
            aus.append({"n": r["n"], "zaehlung": json.loads(r["zaehlung"]), "voll_richtig": r["voll_richtig"]} if r
                       else {"n": 0, "zaehlung": [0] * len(f["antworten"]), "voll_richtig": 0})
        return aus

    def auswertung(self, sitzung_id: int) -> dict:
        s = self.sitzung(sitzung_id)
        erg = self.ergebnisse(sitzung_id)
        return {"sitzung": {k: s[k] for k in ("id", "titel", "gestartet", "beendet")},
                "fragen": s["fragen"], "ergebnisse": erg, "gesamt": logik.gesamt(s["fragen"], erg)}

    def sitzungen(self) -> list:
        aus = []
        for r in self._q("SELECT id, titel, gestartet, beendet, fragen FROM sitzungen WHERE beendet IS NOT NULL "
                         "ORDER BY gestartet DESC, id DESC"):
            erg = self.ergebnisse(r["id"])
            g = logik.gesamt(json.loads(r["fragen"]), erg)
            aus.append({"id": r["id"], "titel": r["titel"], "gestartet": r["gestartet"], "beendet": r["beendet"], **g})
        return aus

    def sitzung_loeschen(self, sitzung_id: int):
        s = self.sitzung(sitzung_id)
        if not s["beendet"]:
            raise Fehler("Eine laufende Umfrage erst beenden.")
        self._q("DELETE FROM sitzungen WHERE id = ?", sitzung_id)


class _Transaktion:
    def __init__(self, sp):
        self.sp = sp

    def __enter__(self):
        self.sp.sperre.acquire()
        self.sp.db.execute("BEGIN IMMEDIATE")

    def __exit__(self, typ, wert, tb):
        try:
            self.sp.db.execute("ROLLBACK" if typ else "COMMIT")
        finally:
            self.sp.sperre.release()
        return False
