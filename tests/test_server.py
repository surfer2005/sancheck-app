import json
import urllib.error
import urllib.request

import pytest

from sancheck import server
from sancheck.speicher import Speicher


@pytest.fixture
def srv(tmp_path):
    s = server.starten(Speicher(tmp_path / "t.sqlite"), 0, host="127.0.0.1")
    yield s
    s.anhalten()


def rufe(srv, methode, pfad, daten=None):
    url = f"http://127.0.0.1:{srv.server_address[1]}{pfad}"
    req = urllib.request.Request(url, method=methode, data=json.dumps(daten).encode() if daten is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def test_seiten_und_schriften_lokal(srv):
    for pfad in ("/", "/lehrer", "/static/style.css", "/static/lehrer.js", "/static/schriften/inter-latin-400-normal.woff2"):
        assert rufe(srv, "GET", pfad)[0] == 200, pfad
    assert rufe(srv, "GET", "/static/../speicher.py")[0] == 404
    # keine Abhängigkeit von Internet-Adressen
    for pfad in ("/", "/lehrer", "/static/style.css", "/static/lehrer.js"):
        inhalt = rufe(srv, "GET", pfad)[1].decode()
        assert "https://" not in inhalt and "http://fonts" not in inhalt, pfad


def test_lehrer_nur_lokal(srv, monkeypatch):
    monkeypatch.setattr(server, "LOKAL", set())
    status, inhalt, _ = rufe(srv, "GET", "/api/lehrer/zustand")
    assert status == 403
    assert rufe(srv, "GET", "/lehrer")[0] == 403
    assert rufe(srv, "GET", "/api/zustand")[0] == 200


def test_ablauf_ueber_http(srv):
    z = json.loads(rufe(srv, "GET", "/api/lehrer/zustand")[1])
    assert "WIFI:" not in z["qr_wlan"] and z["qr_wlan"].startswith("<svg")
    assert json.loads(rufe(srv, "GET", "/api/zustand?k=handy0001")[1])["phase"] == "warten"
    sitzung = json.loads(rufe(srv, "POST", "/api/lehrer/starten", {})[1])["sitzung"]
    h = json.loads(rufe(srv, "GET", "/api/zustand?k=handy0001")[1])
    assert h["phase"] == "frage" and h["idx"] == 0 and len(h["antworten"]) >= 2 and "richtig" not in h
    for _ in range(3):   # doppelt und dreifach abgeschickt
        assert rufe(srv, "POST", "/api/antwort", {"k": "handy0001", "sitzung": sitzung, "idx": 0, "auswahl": [1]})[0] == 200
    z = json.loads(rufe(srv, "GET", "/api/lehrer/zustand")[1])
    assert z["sitzung"]["ergebnis"]["n"] == 1 and z["sitzung"]["ergebnis"]["zaehlung"][1] == 1
    assert json.loads(rufe(srv, "GET", "/api/zustand?k=handy0001")[1])["meine"] == [1]
    rufe(srv, "POST", "/api/lehrer/steuern", {"aktiv": 1})
    assert rufe(srv, "POST", "/api/antwort", {"k": "handy0001", "sitzung": sitzung, "idx": 0, "auswahl": [1]})[0] == 400
    rufe(srv, "POST", "/api/lehrer/beenden")
    assert json.loads(rufe(srv, "GET", "/api/zustand?k=handy0001")[1])["phase"] == "ende"
    aus = json.loads(rufe(srv, "GET", f"/api/lehrer/sitzungen/{sitzung}")[1])
    assert aus["ergebnisse"][0]["n"] == 1 and aus["sitzung"]["beendet"]


def test_export_als_datei(srv):
    sid = json.loads(rufe(srv, "GET", "/api/lehrer/zustand")[1])["saetze"][0]["id"]
    status, inhalt, kopf = rufe(srv, "GET", f"/api/lehrer/saetze/{sid}/export")
    assert status == 200 and "attachment" in kopf["Content-Disposition"]
    assert len(json.loads(inhalt)["fragen"]) == 83


def test_fenster_ohne_gui(srv):
    d = json.loads(rufe(srv, "POST", "/api/lehrer/fenster", {"aktion": "drucken"})[1])
    assert d == {"ok": False, "gui": False}


def test_app_ohne_qt_importierbar():
    import sancheck.app  # noqa: F401  (Qt wird erst in mit_fenster geladen)
