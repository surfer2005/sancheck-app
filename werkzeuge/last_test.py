"""Lasttest: 60 simulierte Handys stimmen gleichzeitig ab.

Startet SANcheck ohne Fenster mit leerer Datenbank (oder nutzt --url), lässt jedes Handy einen
Ereignisstrom (SSE) offen halten, gleichzeitig antworten, teils doppelt absenden und Antworten
ändern, blättert weiter und prüft am Ende Zählung, Auswertung und das Löschen der Stimmen.

Aufruf:  python werkzeuge/last_test.py [--handys 60] [--fragen 3]
"""

import argparse
import http.client
import json
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent


def anfrage(basis, methode, pfad, daten=None):
    req = urllib.request.Request(basis + pfad, method=methode,
                                 data=json.dumps(daten).encode() if daten is not None else None,
                                 headers={"Content-Type": "application/json"} if daten is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


class Handy:
    def __init__(self, nr, host, port):
        self.nr = nr
        self.kennung = f"lasttest{nr:04d}x{random.getrandbits(32):08x}"
        self.host, self.port = host, port
        self.ereignisse = []          # (Zeit, Zustand)
        self.lock = threading.Lock()
        self.stopp = False

    def strom(self):
        """Hält den Ereignisstrom offen und merkt sich jeden Zustand."""
        c = http.client.HTTPConnection(self.host, self.port, timeout=60)
        c.request("GET", f"/api/ereignisse?k={self.kennung}")
        r = c.getresponse()
        puffer = b""
        while not self.stopp:
            try:
                stueck = r.read1(4096)
            except (OSError, http.client.HTTPException):
                break
            if not stueck:
                break
            puffer += stueck
            while b"\n\n" in puffer:
                block, puffer = puffer.split(b"\n\n", 1)
                zeilen = block.decode().splitlines()
                if "event: zustand" in zeilen:
                    daten = next(z[6:] for z in zeilen if z.startswith("data: "))
                    with self.lock:
                        self.ereignisse.append((time.time(), json.loads(daten)))
        c.close()

    def letzter(self):
        with self.lock:
            return self.ereignisse[-1][1] if self.ereignisse else None


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--handys", type=int, default=60)
    a.add_argument("--fragen", type=int, default=3)
    a.add_argument("--port", type=int, default=18765)
    args = a.parse_args()
    random.seed(7)

    daten = tempfile.mkdtemp(prefix="sancheck-last-")
    proz = subprocess.Popen([sys.executable, str(WURZEL / "start.py"), "--ohne-fenster", "--port", str(args.port),
                             "--daten", daten], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    basis = f"http://127.0.0.1:{args.port}"
    fehler = []
    try:
        for _ in range(50):
            try:
                if anfrage(basis, "GET", "/api/ping")[0] == 200:
                    break
            except OSError:
                time.sleep(0.2)
        _, z = anfrage(basis, "GET", "/api/lehrer/zustand")
        satz = z["saetze"][0]["id"]

        handys = [Handy(i, "127.0.0.1", args.port) for i in range(args.handys)]
        faeden = [threading.Thread(target=h.strom, daemon=True) for h in handys]
        for t in faeden:
            t.start()
        time.sleep(1.0)
        warten = sum(1 for h in handys if (h.letzter() or {}).get("phase") == "warten")
        print(f"{args.handys} Ereignisströme offen, davon {warten} im Wartebildschirm")
        if warten != args.handys:
            fehler.append(f"nur {warten} Handys im Wartebildschirm")

        t0 = time.time()
        status, d = anfrage(basis, "POST", "/api/lehrer/starten", {"satz_id": satz})
        sitzung = d["sitzung"]
        erwartet_alle = []
        for idx in range(args.fragen):
            if idx:
                t0 = time.time()
                anfrage(basis, "POST", "/api/lehrer/steuern", {"aktiv": idx})
            # warten, bis alle Handys die Frage per SSE bekommen haben
            ende = time.time() + 10
            while time.time() < ende:
                da = [h for h in handys if (h.letzter() or {}).get("idx") == idx and h.letzter().get("phase") == "frage"]
                if len(da) == len(handys):
                    break
                time.sleep(0.02)
            verzug = max(next(t for t, s in h.ereignisse if s.get("idx") == idx and s.get("phase") == "frage") for h in handys) - t0
            print(f"Frage {idx + 1}: {len(da)} von {len(handys)} Handys haben sie per SSE bekommen, spätestens nach {verzug * 1000:.0f} ms")
            if len(da) != len(handys):
                fehler.append(f"Frage {idx + 1}: nicht alle Handys erreicht")
            frage = handys[0].letzter()
            anzahl = len(frage["antworten"])

            # jedes Handy kreuzt zufällig an; jedes dritte schickt doppelt, jedes fünfte ändert seine Antwort
            endgueltig = {}
            plan = []
            for h in handys:
                wahl = sorted(random.sample(range(anzahl), random.randint(1, anzahl)))
                plan.append((h, wahl))
                if h.nr % 3 == 0:
                    plan.append((h, wahl))
                if h.nr % 5 == 0:
                    neu = sorted(random.sample(range(anzahl), random.randint(1, anzahl)))
                    plan.append((h, neu))
                    wahl = neu
                endgueltig[h.kennung] = wahl
            # je Handy die 1., 2., 3. Sendung in eigener Welle (gleichzeitig über alle Handys), damit die Reihenfolge stimmt
            wellen, zaehl = [[], [], []], {}
            for h, wahl in plan:
                n = zaehl.get(h.kennung, 0)
                wellen[n].append((h, wahl))
                zaehl[h.kennung] = n + 1
            for welle in [w for w in wellen if w]:
                ergebnisse = []
                start = threading.Barrier(len(welle))

                def senden(h, wahl):
                    start.wait()
                    ergebnisse.append(anfrage(basis, "POST", "/api/antwort",
                                              {"k": h.kennung, "sitzung": sitzung, "idx": idx, "auswahl": wahl})[0])
                tt = [threading.Thread(target=senden, args=x) for x in welle]
                t1 = time.time()
                for t in tt:
                    t.start()
                for t in tt:
                    t.join()
                ok = ergebnisse.count(200)
                print(f"  {len(welle)} Antworten gleichzeitig gesendet, {ok} angenommen in {(time.time() - t1) * 1000:.0f} ms")
                if ok != len(welle):
                    fehler.append(f"Frage {idx + 1}: {len(welle) - ok} Antworten abgelehnt")
            erwartet = [0] * anzahl
            for wahl in endgueltig.values():
                for k in wahl:
                    erwartet[k] += 1
            _, z = anfrage(basis, "GET", "/api/lehrer/zustand")
            erg = z["sitzung"]["ergebnis"]
            print(f"  Zählung Server {erg['zaehlung']} (n={erg['n']}), erwartet {erwartet} (n={len(endgueltig)})")
            if erg["zaehlung"] != erwartet or erg["n"] != len(endgueltig):
                fehler.append(f"Frage {idx + 1}: Zählung weicht ab")
            erwartet_alle.append((erwartet, len(endgueltig)))

        # geschlossene Abstimmung nimmt nichts mehr an
        anfrage(basis, "POST", "/api/lehrer/steuern", {"offen": False})
        st, d = anfrage(basis, "POST", "/api/antwort", {"k": handys[0].kennung, "sitzung": sitzung,
                                                         "idx": args.fragen - 1, "auswahl": [0]})
        print(f"Antwort nach dem Schließen: HTTP {st} – {d.get('fehler')}")
        if st != 400:
            fehler.append("geschlossene Abstimmung nahm eine Antwort an")

        anfrage(basis, "POST", "/api/lehrer/beenden")
        time.sleep(0.5)
        ende = sum(1 for h in handys if (h.letzter() or {}).get("phase") == "ende")
        print(f"Nach „Umfrage beenden“: {ende} von {len(handys)} Handys zeigen „Danke fürs Mitmachen“")
        if ende != len(handys):
            fehler.append("nicht alle Handys haben das Ende bekommen")
        _, aus = anfrage(basis, "GET", f"/api/lehrer/sitzungen/{sitzung}")
        for idx, (erwartet, n) in enumerate(erwartet_alle):
            e = aus["ergebnisse"][idx]
            if e["zaehlung"] != erwartet or e["n"] != n:
                fehler.append(f"Auswertung Frage {idx + 1} weicht ab")
        print(f"Auswertung: Teilnehmer {aus['gesamt']['teilnehmer']}, beantwortet {aus['gesamt']['beantwortet']} von {aus['gesamt']['fragen']}")
        db = sqlite3.connect(os.path.join(daten, "sancheck.sqlite"))
        rest = db.execute("SELECT COUNT(*) FROM stimmen").fetchone()[0]
        kennungen = db.execute("SELECT COUNT(*) FROM stimmen WHERE kennung LIKE 'lasttest%'").fetchone()[0]
        db.close()
        print(f"Einzelne Stimmen in der Datenbank nach dem Beenden: {rest} (Kennungen: {kennungen})")
        if rest:
            fehler.append("Stimmen wurden nicht gelöscht")
        for h in handys:
            h.stopp = True
    finally:
        proz.terminate()
        try:
            proz.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proz.kill()
    print("ERGEBNIS:", "alles in Ordnung" if not fehler else "FEHLER: " + "; ".join(fehler))
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
