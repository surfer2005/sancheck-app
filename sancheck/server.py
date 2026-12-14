"""Eingebauter Webserver: Lehrer-Oberfläche (nur 127.0.0.1) und Schülerseite (für die Handys im WLAN).

Live-Aktualisierung über Server-Sent Events; die Seiten fragen zusätzlich alle 2 s ab, falls der
Ereignisstrom abreißt.
"""

import json
import mimetypes
import re
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import segno

from . import __version__, logik, netz
from .speicher import Fehler, Speicher

WEB = Path(__file__).with_name("web")
LOKAL = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
KENNUNG = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def qr_svg(text: str) -> str:
    return segno.make(text, error="m", micro=False).svg_inline(scale=1, border=0, omitsize=True)


class Zustand:
    """Was nur im Arbeitsspeicher lebt: Beamer-Ansicht, verbundene Handys, Versionszähler für die Ereignisse."""

    def __init__(self):
        self.bedingung = threading.Condition()
        self.v_frage = 0      # ändert sich, wenn sich für die Handys etwas ändert
        self.v_lehrer = 0     # ändert sich bei jeder Änderung (auch bei jeder Stimme)
        self.beamer_qr = False
        self.auswertung_id = None   # nach „Umfrage beenden“ zeigt der Beamer diese Auswertung
        self.beendet_id = None      # Handys sehen „Umfrage beendet“, bis eine neue startet
        self.geraete = {}           # Kennung → zuletzt gesehen (nur im Arbeitsspeicher)
        self.stopp = False

    def melden(self, fuer_handys=True):
        with self.bedingung:
            self.v_lehrer += 1
            if fuer_handys:
                self.v_frage += 1
            self.bedingung.notify_all()

    def gesehen(self, kennung):
        if kennung:
            self.geraete[kennung] = time.time()

    def verbunden(self) -> int:
        grenze = time.time() - 45
        for k in [k for k, t in self.geraete.items() if t < grenze]:
            self.geraete.pop(k, None)
        return len(self.geraete)


class SANcheckServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, adresse, speicher: Speicher, gui=None):
        super().__init__(adresse, Handler)
        self.speicher = speicher
        self.zustand = Zustand()
        self.gui = gui   # Objekt mit vollbild(bool), drucken(), pdf(name) – nur in der Mac-App

    def anhalten(self):
        self.zustand.stopp = True
        with self.zustand.bedingung:
            self.zustand.bedingung.notify_all()
        self.shutdown()
        self.server_close()

    # ---------- Zustände für die Seiten ----------
    def handy_zustand(self, kennung) -> dict:
        sp, z = self.speicher, self.zustand
        s = sp.laufende_sitzung()
        if not s:
            return {"phase": "ende" if z.beendet_id else "warten"}
        f = s["fragen"][s["aktiv"]]
        return {
            "phase": "frage", "sitzung": s["id"], "idx": s["aktiv"], "anzahl": len(s["fragen"]),
            "nr": f["nr"], "text": f["text"], "antworten": f["antworten"], "offen": s["offen"],
            "meine": sp.meine_stimme(s["id"], s["aktiv"], kennung) if kennung else None,
        }

    def adresse_handys(self) -> str:
        e = self.speicher.einstellungen()
        ip = netz.beste_adresse(e["ip"])
        port = self.server_address[1]
        return f"{ip}:{port}" if port != 80 else ip

    def lehrer_zustand(self) -> dict:
        sp, z = self.speicher, self.zustand
        e = sp.einstellungen()
        adresse = self.adresse_handys()
        url = f"http://{adresse}/"
        wlan = logik.wlan_qr_text(e["ssid"], e["kennwort"])
        aus = {
            "version": __version__,
            "einstellungen": e,
            "adresse": adresse, "url": url,
            "qr_wlan": qr_svg(wlan), "qr_url": qr_svg(url),
            "saetze": sp.saetze(),
            "beamer_qr": z.beamer_qr,
            "auswertung_id": z.auswertung_id,
            "verbunden": z.verbunden(),
            "sitzung": None,
            "port_laeuft": self.server_address[1],
        }
        s = sp.laufende_sitzung()
        if s:
            stimmen = sp.stimmen_frage(s["id"], s["aktiv"])
            f = s["fragen"][s["aktiv"]]
            erg = logik.ergebnis_frage(f, stimmen)
            aus["sitzung"] = {
                "id": s["id"], "titel": s["titel"], "aktiv": s["aktiv"], "anzahl": len(s["fragen"]),
                "zeigen": s["zeigen"], "offen": s["offen"], "loesung": s["loesung"],
                "frage": f, "ergebnis": erg,
                "teilnehmer": max(z.verbunden(), sp.kennungen(s["id"]), erg["n"]),
            }
        return aus


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SANcheck"
    sys_version = ""

    def log_message(self, format, *args):   # keine Zugriffsprotokolle (Datenschutz, Ruhe im Terminal)
        pass

    # ---------- Antworten ----------
    def _senden(self, status, inhalt: bytes, typ, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(inhalt)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(inhalt)

    def _json(self, daten, status=200, extra=None):
        self._senden(status, json.dumps(daten, ensure_ascii=False).encode("utf-8"),
                     "application/json; charset=utf-8", extra)

    def _fehler(self, text, status=400):
        self._json({"fehler": text}, status)

    def _datei(self, pfad: Path):
        if not pfad.is_file():
            return self._fehler("Nicht gefunden.", 404)
        typ = mimetypes.guess_type(pfad.name)[0] or "application/octet-stream"
        if pfad.suffix == ".woff2":
            typ = "font/woff2"
        if typ.startswith("text/") or typ in ("application/javascript",):
            typ += "; charset=utf-8"
        self._senden(200, pfad.read_bytes(), typ)

    def _koerper(self):
        laenge = int(self.headers.get("Content-Length") or 0)
        if laenge > 5_000_000:
            raise Fehler("Die Daten sind zu groß.")
        roh = self.rfile.read(laenge) if laenge else b""
        if not roh:
            return {}
        try:
            return json.loads(roh.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise Fehler("Ungültige Daten.")

    def _lokal(self) -> bool:
        return self.client_address[0] in LOKAL

    def _kennung(self, angegeben=None):
        k = angegeben or ""
        if not k:
            c = SimpleCookie(self.headers.get("Cookie") or "")
            if "sancheck" in c:
                k = c["sancheck"].value
        return k if KENNUNG.match(k or "") else None

    # ---------- Verteilung ----------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        self._verteilen("GET")

    def do_POST(self):
        self._verteilen("POST")

    def do_PUT(self):
        self._verteilen("PUT")

    def do_DELETE(self):
        self._verteilen("DELETE")

    def _verteilen(self, methode):
        url = urlparse(self.path)
        pfad, query = url.path, parse_qs(url.query)
        try:
            if pfad.startswith("/lehrer") or pfad.startswith("/api/lehrer"):
                if not self._lokal():
                    return self._fehler("Die Lehrer-Oberfläche ist nur auf dem Mac selbst erreichbar.", 403)
                return self._lehrer(methode, pfad, query)
            return self._oeffentlich(methode, pfad, query)
        except Fehler as e:
            return self._fehler(str(e))
        except (BrokenPipeError, ConnectionResetError):
            return None

    # ---------- Schülerseite ----------
    def _oeffentlich(self, methode, pfad, query):
        srv: SANcheckServer = self.server
        if methode == "GET" and pfad in ("/", "/index.html"):
            return self._datei(WEB / "schueler.html")
        if methode == "GET" and pfad.startswith("/static/"):
            name = pfad[len("/static/"):]
            if not re.fullmatch(r"[a-z0-9_-]+(/[A-Za-z0-9_.-]+)?\.(css|js|woff2|svg|png)", name):
                return self._fehler("Nicht gefunden.", 404)
            return self._datei(WEB / name)
        if methode == "GET" and pfad == "/api/ping":
            return self._json({"ok": True})
        if methode == "GET" and pfad == "/api/zustand":
            k = self._kennung((query.get("k") or [""])[0])
            srv.zustand.gesehen(k)
            return self._json(srv.handy_zustand(k))
        if methode == "POST" and pfad == "/api/antwort":
            b = self._koerper()
            k = self._kennung(b.get("k"))
            if not k:
                return self._fehler("Ungültige Kennung des Handys.")
            srv.zustand.gesehen(k)
            try:
                auswahl = srv.speicher.stimme_abgeben(int(b.get("sitzung") or 0), int(b.get("idx") or 0),
                                                      k, b.get("auswahl"))
            except (TypeError, ValueError):
                return self._fehler("Ungültige Daten.")
            srv.zustand.melden(fuer_handys=False)
            return self._json({"ok": True, "meine": auswahl})
        if methode == "GET" and pfad == "/api/ereignisse":
            k = self._kennung((query.get("k") or [""])[0])
            return self._ereignisse(lambda: srv.handy_zustand(k), "v_frage", kennung=k)
        return self._fehler("Nicht gefunden.", 404)

    def _ereignisse(self, erzeugen, versionsfeld, kennung=None, pause=0.0):
        """Server-Sent Events: sendet den Zustand bei jeder Änderung, sonst alle 15 s ein Lebenszeichen."""
        srv: SANcheckServer = self.server
        z = srv.zustand
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True
        zuletzt = None
        try:
            self.wfile.write(b"retry: 2000\n\n")
            while not z.stopp:
                with z.bedingung:
                    z.bedingung.wait_for(lambda: getattr(z, versionsfeld) != zuletzt or z.stopp, timeout=15)
                    aktuell = getattr(z, versionsfeld)
                if z.stopp:
                    break
                z.gesehen(kennung)
                if aktuell != zuletzt:
                    zuletzt = aktuell
                    daten = json.dumps(erzeugen(), ensure_ascii=False)
                    self.wfile.write(f"event: zustand\ndata: {daten}\n\n".encode("utf-8"))
                    if pause:
                        time.sleep(pause)   # Lehrer-Balken höchstens ein paar Mal je Sekunde neu zeichnen
                else:
                    self.wfile.write(b"event: lebt\ndata: 1\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    # ---------- Lehrer-Oberfläche ----------
    def _lehrer(self, methode, pfad, query):
        srv: SANcheckServer = self.server
        sp, z = srv.speicher, srv.zustand
        if methode == "GET" and pfad in ("/lehrer", "/lehrer/"):
            return self._datei(WEB / "lehrer.html")
        if methode == "GET" and pfad == "/api/lehrer/zustand":
            return self._json(srv.lehrer_zustand())
        if methode == "GET" and pfad == "/api/lehrer/ereignisse":
            return self._ereignisse(srv.lehrer_zustand, "v_lehrer", pause=0.25)

        # Ablauf der Umfrage
        if methode == "POST" and pfad == "/api/lehrer/starten":
            b = self._koerper()
            satz_id = b.get("satz_id") or sp.einstellungen()["satz_id"]
            if not satz_id:
                return self._fehler("Bitte zuerst einen Fragensatz wählen.")
            s = sp.sitzung_starten(int(satz_id))
            z.beamer_qr, z.auswertung_id, z.beendet_id = False, None, None
            z.melden()
            return self._json({"ok": True, "sitzung": s["id"]})
        if methode == "POST" and pfad == "/api/lehrer/steuern":
            b = self._koerper()
            if "beamer_qr" in b:
                z.beamer_qr = bool(b["beamer_qr"])
            s = sp.laufende_sitzung()
            felder = {k: b[k] for k in ("aktiv", "zeigen", "offen", "loesung") if k in b}
            if s and felder:
                if "aktiv" in felder and int(felder["aktiv"]) != s["aktiv"]:
                    felder.setdefault("offen", True)      # neue Frage: Abstimmung offen, Lösung verdeckt
                    felder.setdefault("loesung", False)
                sp.sitzung_setzen(s["id"], **felder)
            z.melden(fuer_handys=bool(felder))
            return self._json({"ok": True})
        if methode == "POST" and pfad == "/api/lehrer/beenden":
            s = sp.laufende_sitzung()
            if not s:
                return self._fehler("Es läuft keine Umfrage.")
            sp.sitzung_beenden(s["id"])
            z.auswertung_id, z.beendet_id, z.beamer_qr = s["id"], s["id"], False
            z.melden()
            return self._json({"ok": True, "sitzung": s["id"]})
        if methode == "POST" and pfad == "/api/lehrer/neu":
            z.auswertung_id = None
            z.melden(fuer_handys=False)
            return self._json({"ok": True})

        # frühere Umfragen
        if methode == "GET" and pfad == "/api/lehrer/sitzungen":
            return self._json(sp.sitzungen())
        m = re.fullmatch(r"/api/lehrer/sitzungen/(\d+)", pfad)
        if m and methode == "GET":
            return self._json(sp.auswertung(int(m.group(1))))
        if m and methode == "DELETE":
            sp.sitzung_loeschen(int(m.group(1)))
            if z.auswertung_id == int(m.group(1)):
                z.auswertung_id = None
            z.melden(fuer_handys=False)
            return self._json({"ok": True})

        # Fragensätze und Fragen
        if methode == "POST" and pfad == "/api/lehrer/saetze":
            b = self._koerper()
            sid = sp.satz_anlegen(b.get("titel"))
            z.melden(fuer_handys=False)
            return self._json({"ok": True, "id": sid})
        m = re.fullmatch(r"/api/lehrer/saetze/(\d+)", pfad)
        if m:
            sid = int(m.group(1))
            if methode == "GET":
                return self._json(sp.satz(sid))
            if methode == "PUT":
                sp.satz_umbenennen(sid, self._koerper().get("titel"))
            elif methode == "DELETE":
                sp.satz_loeschen(sid)
            z.melden(fuer_handys=False)
            return self._json({"ok": True})
        m = re.fullmatch(r"/api/lehrer/saetze/(\d+)/fragen", pfad)
        if m and methode == "POST":
            fid = sp.frage_speichern(int(m.group(1)), self._koerper())
            z.melden(fuer_handys=False)
            return self._json({"ok": True, "id": fid})
        m = re.fullmatch(r"/api/lehrer/saetze/(\d+)/fragen/(\d+)", pfad)
        if m and methode == "PUT":
            sp.frage_speichern(int(m.group(1)), self._koerper(), int(m.group(2)))
            z.melden(fuer_handys=False)
            return self._json({"ok": True})
        m = re.fullmatch(r"/api/lehrer/fragen/(\d+)", pfad)
        if m and methode == "DELETE":
            sp.frage_loeschen(int(m.group(1)))
            z.melden(fuer_handys=False)
            return self._json({"ok": True})
        m = re.fullmatch(r"/api/lehrer/fragen/(\d+)/verschieben", pfad)
        if m and methode == "POST":
            sp.frage_verschieben(int(m.group(1)), int(self._koerper().get("richtung") or 1))
            return self._json({"ok": True})
        m = re.fullmatch(r"/api/lehrer/saetze/(\d+)/export", pfad)
        if m and methode == "GET":
            daten = sp.satz_export(int(m.group(1)))
            name = re.sub(r"[^\w .-]+", "", daten["titel"]).strip() or "Fragen"
            inhalt = json.dumps(daten, ensure_ascii=False, indent=2).encode("utf-8")
            return self._senden(200, inhalt, "application/json; charset=utf-8", {
                "Content-Disposition": f"attachment; filename=\"fragen.json\"; filename*=UTF-8''{quote(name + '.json')}"})
        if methode == "POST" and pfad == "/api/lehrer/import":
            b = self._koerper()
            sid = sp.satz_import(b.get("daten"), b.get("titel"))
            z.melden(fuer_handys=False)
            return self._json({"ok": True, "id": sid})

        # Einstellungen
        if methode == "GET" and pfad == "/api/lehrer/einstellungen":
            return self._json(sp.einstellungen())
        if methode == "PUT" and pfad == "/api/lehrer/einstellungen":
            e = sp.einstellungen_setzen(self._koerper())
            z.melden(fuer_handys=False)
            return self._json({"ok": True, "einstellungen": e,
                               "neustart": e["port"] != srv.server_address[1]})
        if methode == "GET" and pfad == "/api/lehrer/adressen":
            return self._json(netz.adressen(frisch=True))

        # Fenster der Mac-App (Vollbild, Drucken, PDF)
        if methode == "POST" and pfad == "/api/lehrer/fenster":
            b = self._koerper()
            if not srv.gui:
                return self._json({"ok": False, "gui": False})
            aktion = b.get("aktion")
            if aktion == "vollbild":
                srv.gui.vollbild(bool(b.get("an", True)))
            elif aktion == "drucken":
                srv.gui.drucken()
            elif aktion == "pdf":
                srv.gui.pdf(str(b.get("name") or "SANcheck-Auswertung.pdf"))
            else:
                return self._fehler("Unbekannte Aktion.")
            return self._json({"ok": True, "gui": True})
        return self._fehler("Nicht gefunden.", 404)


def starten(speicher: Speicher, port: int, gui=None, host="0.0.0.0") -> SANcheckServer:
    srv = SANcheckServer((host, port), speicher, gui)
    threading.Thread(target=srv.serve_forever, name="sancheck-server", daemon=True).start()
    return srv
