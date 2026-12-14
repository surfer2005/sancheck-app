from sancheck import logik


def test_wlan_qr_mit_kennwort():
    assert logik.wlan_qr_text("SANcheck", "Bodensee26") == "WIFI:T:WPA;S:SANcheck;P:Bodensee26;;"


def test_wlan_qr_ohne_kennwort_ist_offen():
    assert logik.wlan_qr_text("SANcheck", "") == "WIFI:T:nopass;S:SANcheck;;"


def test_wlan_qr_sonderzeichen_werden_geschuetzt():
    # \ ; , : " bekommen einen Backslash
    assert logik.wlan_teil('a\\b;c,d:e"f') == 'a\\\\b\\;c\\,d\\:e\\"f'
    assert logik.wlan_qr_text('Raum;1', 'pa:ss,"wo\\rt') == 'WIFI:T:WPA;S:Raum\\;1;P:pa\\:ss\\,\\"wo\\\\rt;;'


def test_wlan_qr_umlaute_bleiben():
    assert logik.wlan_qr_text("Übungsraum", "Grüße2026") == "WIFI:T:WPA;S:Übungsraum;P:Grüße2026;;"


def test_kennwort_laenge():
    assert logik.kennwort_fehler("") is None
    assert logik.kennwort_fehler("1234567") is not None
    assert logik.kennwort_fehler("12345678") is None
    assert logik.kennwort_fehler("x" * 63) is None
    assert logik.kennwort_fehler("x" * 64) is not None


def test_ssid_und_port():
    assert logik.ssid_fehler("") is not None
    assert logik.ssid_fehler("SANcheck") is None
    assert logik.ssid_fehler("ä" * 17) is not None   # 34 Byte
    assert logik.port_fehler(8080) is None
    assert logik.port_fehler("80") is not None
    assert logik.port_fehler("abc") is not None


def test_zaehlen_und_voll_richtig():
    stimmen = [[0, 1], [1], [0, 1], [2], [0, 1, 2]]
    assert logik.zaehlen(stimmen, 4) == [3, 4, 2, 0]
    assert logik.voll_richtig(stimmen, [0, 1]) == 2
    assert logik.voll_richtig(stimmen, [1]) == 1
    assert logik.voll_richtig([], [0]) == 0


def test_ergebnis_und_gesamt():
    frage = {"antworten": ["a", "b", "c"], "richtig": [1]}
    e = logik.ergebnis_frage(frage, [[1], [0, 1], [1]])
    assert e == {"n": 3, "zaehlung": [1, 3, 0], "voll_richtig": 2}
    leer = logik.ergebnis_frage(frage, [])
    g = logik.gesamt([frage, frage], [e, leer])
    assert g == {"teilnehmer": 3, "beantwortet": 1, "fragen": 2, "anteil_richtig": 67}
    assert logik.gesamt([frage], [leer])["anteil_richtig"] is None


def test_auswahl_bereinigen():
    assert logik.auswahl_bereinigen([2, 0, 2], 4) == [0, 2]
    assert logik.auswahl_bereinigen([], 4) is None
    assert logik.auswahl_bereinigen([4], 4) is None
    assert logik.auswahl_bereinigen([-1], 4) is None
    assert logik.auswahl_bereinigen("0", 4) is None
    assert logik.auswahl_bereinigen([True], 4) is None
    assert logik.auswahl_bereinigen(["1"], 4) == [1]


def test_frage_pruefen():
    f, fehler = logik.frage_pruefen({"nr": " 1.1 ", "text": " Frage ", "antworten": ["a", "", "c"], "richtig": [2]})
    assert fehler is None and f == {"nr": "1.1", "text": "Frage", "antworten": ["a", "c"], "richtig": [1]}
    assert logik.frage_pruefen({"text": "x", "antworten": ["a"], "richtig": [0]})[1]
    assert logik.frage_pruefen({"text": "x", "antworten": ["a", "b"], "richtig": []})[1]
    assert logik.frage_pruefen({"text": "", "antworten": ["a", "b"], "richtig": [0]})[1]
    assert logik.frage_pruefen({"text": "x", "antworten": list("abcdefg"), "richtig": [0]})[1]


def test_fragen_aus_json():
    titel, fragen, fehler = logik.fragen_aus_json({"titel": "T", "fragen": [{"text": "x", "antworten": ["a", "b"], "richtig": [0]}]})
    assert fehler is None and titel == "T" and len(fragen) == 1
    assert logik.fragen_aus_json([])[2]
    assert logik.fragen_aus_json({"fragen": [{"text": "x", "antworten": ["a"], "richtig": [0]}]})[2].startswith("Frage 1")
