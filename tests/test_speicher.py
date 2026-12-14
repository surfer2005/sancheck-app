import pytest

from sancheck.speicher import Fehler, Speicher

K1, K2, K3 = "handy0001", "handy0002", "handy0003"


@pytest.fixture
def sp(tmp_path):
    return Speicher(tmp_path / "t.sqlite")


def test_startbestand_83_fragen(sp):
    saetze = sp.saetze()
    assert len(saetze) == 1 and saetze[0]["anzahl"] == 83
    assert saetze[0]["titel"] == "SANcheck · 1. Minute"
    assert sp.einstellungen()["satz_id"] == saetze[0]["id"]


def test_startbestand_kommt_nach_loeschen_nicht_wieder(tmp_path):
    pfad = tmp_path / "t.sqlite"
    sp = Speicher(pfad)
    sp.satz_loeschen(sp.saetze()[0]["id"])
    assert Speicher(pfad).saetze() == []


def test_einstellungen_pruefen(sp):
    with pytest.raises(Fehler):
        sp.einstellungen_setzen({"kennwort": "kurz"})
    e = sp.einstellungen_setzen({"ssid": "Raum 3", "kennwort": "Bodensee26", "kennwort_zeigen": False, "port": 9000, "ip": "192.168.50.10"})
    assert e["ssid"] == "Raum 3" and e["port"] == 9000 and e["kennwort_zeigen"] is False and e["ip"] == "192.168.50.10"


def satz_mit_zwei_fragen(sp):
    sid = sp.satz_anlegen("Test")
    sp.frage_speichern(sid, {"nr": "1", "text": "Eins?", "antworten": ["a", "b", "c"], "richtig": [0, 2]})
    sp.frage_speichern(sid, {"nr": "2", "text": "Zwei?", "antworten": ["x", "y"], "richtig": [1]})
    return sid


def test_stimme_idempotent_und_aenderbar(sp):
    s = sp.sitzung_starten(satz_mit_zwei_fragen(sp))
    sp.stimme_abgeben(s["id"], 0, K1, [0, 2])
    sp.stimme_abgeben(s["id"], 0, K1, [0, 2])      # doppelt abgeschickt
    sp.stimme_abgeben(s["id"], 0, K2, [1])
    sp.stimme_abgeben(s["id"], 0, K2, [0, 2])      # geändert
    assert sorted(sp.stimmen_frage(s["id"], 0)) == [[0, 2], [0, 2]]
    erg = sp.ergebnisse(s["id"])[0]
    assert erg == {"n": 2, "zaehlung": [2, 0, 2], "voll_richtig": 2}
    assert sp.meine_stimme(s["id"], 0, K2) == [0, 2]


def test_stimme_nur_fuer_aktuelle_offene_frage(sp):
    s = sp.sitzung_starten(satz_mit_zwei_fragen(sp))
    with pytest.raises(Fehler):
        sp.stimme_abgeben(s["id"], 1, K1, [0])     # nicht die aktuelle Frage
    with pytest.raises(Fehler):
        sp.stimme_abgeben(s["id"], 0, K1, [7])     # Antwort gibt es nicht
    with pytest.raises(Fehler):
        sp.stimme_abgeben(s["id"], 0, "kurz", [0])  # ungültige Kennung
    sp.sitzung_setzen(s["id"], offen=False)
    with pytest.raises(Fehler):
        sp.stimme_abgeben(s["id"], 0, K1, [0])
    sp.sitzung_setzen(s["id"], aktiv=1, offen=True)
    sp.stimme_abgeben(s["id"], 1, K1, [1])
    with pytest.raises(Fehler):
        sp.sitzung_setzen(s["id"], aktiv=5)


def test_beenden_loescht_stimmen_und_behaelt_zaehlung(sp):
    s = sp.sitzung_starten(satz_mit_zwei_fragen(sp))
    sp.stimme_abgeben(s["id"], 0, K1, [0, 2])
    sp.stimme_abgeben(s["id"], 0, K2, [0])
    sp.sitzung_setzen(s["id"], aktiv=1)
    sp.stimme_abgeben(s["id"], 1, K3, [1])
    aus = sp.sitzung_beenden(s["id"])
    assert sp._eins("SELECT COUNT(*) FROM stimmen")[0] == 0
    assert aus["ergebnisse"][0] == {"n": 2, "zaehlung": [2, 0, 1], "voll_richtig": 1}
    assert aus["ergebnisse"][1] == {"n": 1, "zaehlung": [0, 1], "voll_richtig": 1}
    assert aus["gesamt"] == {"teilnehmer": 2, "beantwortet": 2, "fragen": 2, "anteil_richtig": 67}
    assert sp.laufende_sitzung() is None
    with pytest.raises(Fehler):
        sp.stimme_abgeben(s["id"], 1, K1, [1])
    # Ergebnis bleibt, auch wenn der Fragensatz später geändert oder gelöscht wird
    sp.satz_loeschen(s["satz_id"])
    assert sp.auswertung(s["id"])["ergebnisse"][0]["zaehlung"] == [2, 0, 1]
    assert [x["id"] for x in sp.sitzungen()] == [s["id"]]
    sp.sitzung_loeschen(s["id"])
    assert sp.sitzungen() == []
    assert sp._eins("SELECT COUNT(*) FROM ergebnisse")[0] == 0


def test_neue_sitzung_beendet_alte(sp):
    sid = satz_mit_zwei_fragen(sp)
    a = sp.sitzung_starten(sid)
    sp.stimme_abgeben(a["id"], 0, K1, [0])
    b = sp.sitzung_starten(sid)
    assert sp.sitzung(a["id"])["beendet"] and sp.laufende_sitzung()["id"] == b["id"]
    assert sp._eins("SELECT COUNT(*) FROM stimmen")[0] == 0


def test_fragen_verwalten(sp):
    sid = satz_mit_zwei_fragen(sp)
    ids = [f["id"] for f in sp.satz(sid)["fragen"]]
    sp.frage_verschieben(ids[1], -1)
    assert [f["text"] for f in sp.satz(sid)["fragen"]] == ["Zwei?", "Eins?"]
    sp.frage_speichern(sid, {"nr": "2", "text": "Zwei neu?", "antworten": ["x", "y", "z"], "richtig": [1, 2]}, ids[1])
    assert sp.satz(sid)["fragen"][0]["richtig"] == [1, 2]
    with pytest.raises(Fehler):
        sp.frage_speichern(sid, {"text": "x", "antworten": ["a", "b"], "richtig": []})
    sp.frage_loeschen(ids[0])
    assert len(sp.satz(sid)["fragen"]) == 1
    sp.satz_umbenennen(sid, "Neu")
    assert sp.satz(sid)["titel"] == "Neu"


def test_export_import_rundweg(sp):
    sid = sp.saetze()[0]["id"]
    daten = sp.satz_export(sid)
    neu = sp.satz_import(daten, "Kopie")
    assert sp.satz_export(neu)["fragen"] == daten["fragen"]
    with pytest.raises(Fehler):
        sp.satz_import({"fragen": []})


def test_leerer_satz_startet_nicht(sp):
    with pytest.raises(Fehler):
        sp.sitzung_starten(sp.satz_anlegen("Leer"))
