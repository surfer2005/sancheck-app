"""Reine Regeln ohne Datenbank und ohne Netz – gut testbar."""

import re

BUCHSTABEN = "ABCDEF"
MIN_ANTWORTEN = 2
MAX_ANTWORTEN = 6


def wlan_teil(text: str) -> str:
    """Schützt die Sonderzeichen \\ ; , : " im WLAN-QR-Format mit einem Backslash."""
    return re.sub(r'([\\;,:"])', r"\\\1", text)


def wlan_qr_text(ssid: str, kennwort: str) -> str:
    """WLAN-QR-Code im Standardformat (iPhone und Android verbinden sich nach dem Scannen selbst)."""
    if kennwort:
        return f"WIFI:T:WPA;S:{wlan_teil(ssid)};P:{wlan_teil(kennwort)};;"
    return f"WIFI:T:nopass;S:{wlan_teil(ssid)};;"


def kennwort_fehler(kennwort: str):
    """None, wenn das Kennwort passt (leer = offenes WLAN, sonst 8 bis 63 Zeichen)."""
    if not kennwort:
        return None
    if len(kennwort) < 8 or len(kennwort) > 63:
        return "Das WLAN-Kennwort braucht 8 bis 63 Zeichen (oder leer lassen für ein offenes WLAN)."
    return None


def ssid_fehler(ssid: str):
    if not ssid or not ssid.strip():
        return "Bitte einen WLAN-Namen eingeben."
    if len(ssid.encode("utf-8")) > 32:
        return "Der WLAN-Name darf höchstens 32 Byte lang sein."
    return None


def port_fehler(port):
    try:
        p = int(port)
    except (TypeError, ValueError):
        return "Der Port muss eine Zahl sein."
    if p < 1024 or p > 65535:
        return "Der Port muss zwischen 1024 und 65535 liegen."
    return None


def frage_pruefen(frage: dict):
    """Gibt (bereinigte Frage, None) oder (None, Fehlertext) zurück."""
    text = str(frage.get("text") or "").strip()
    if not text:
        return None, "Bitte eine Frage eingeben."
    antworten_roh = frage.get("antworten") or []
    richtig_roh = set(int(i) for i in (frage.get("richtig") or []))
    antworten, richtig = [], []
    for i, a in enumerate(antworten_roh):
        a = str(a or "").strip()
        if not a:
            continue
        if i in richtig_roh:
            richtig.append(len(antworten))
        antworten.append(a)
    if len(antworten) < MIN_ANTWORTEN:
        return None, "Bitte mindestens zwei Antworten eingeben."
    if len(antworten) > MAX_ANTWORTEN:
        return None, "Höchstens sechs Antworten."
    if not richtig:
        return None, "Bitte mindestens eine Antwort als richtig ankreuzen."
    nr = str(frage.get("nr") or "").strip()
    return {"nr": nr, "text": text, "antworten": antworten, "richtig": richtig}, None


def auswahl_bereinigen(auswahl, anzahl: int):
    """Angekreuzte Antworten eines Handys: nur gültige Indizes, jede einmal, sortiert."""
    if not isinstance(auswahl, (list, tuple)):
        return None
    ergebnis = set()
    for x in auswahl:
        if isinstance(x, bool):
            return None
        try:
            i = int(x)
        except (TypeError, ValueError):
            return None
        if i < 0 or i >= anzahl:
            return None
        ergebnis.add(i)
    if not ergebnis:
        return None
    return sorted(ergebnis)


def zaehlen(stimmen, anzahl: int):
    """stimmen = Liste von Antwortlisten (je Handy eine). Liefert die Anzahl je Antwort."""
    n = [0] * anzahl
    for auswahl in stimmen:
        for k in auswahl:
            if 0 <= k < anzahl:
                n[k] += 1
    return n


def voll_richtig(stimmen, richtig) -> int:
    """Wie viele Handys genau die richtigen Antworten angekreuzt haben (nicht mehr, nicht weniger)."""
    soll = set(richtig)
    return sum(1 for auswahl in stimmen if set(auswahl) == soll)


def prozent(teil: int, ganz: int) -> int:
    return round(teil / ganz * 100) if ganz else 0


def ergebnis_frage(frage: dict, stimmen) -> dict:
    """Ergebnis einer Frage, wie es nach dem Beenden gespeichert wird (ohne Kennungen)."""
    stimmen = list(stimmen)
    return {
        "n": len(stimmen),
        "zaehlung": zaehlen(stimmen, len(frage["antworten"])),
        "voll_richtig": voll_richtig(stimmen, frage["richtig"]),
    }


def gesamt(fragen, ergebnisse) -> dict:
    """Kopfzahlen der Auswertung: Teilnehmer (höchstens je Frage), beantwortete Fragen, Anteil vollständig richtig."""
    teilnehmer = max([e["n"] for e in ergebnisse] or [0])
    beantwortet = sum(1 for e in ergebnisse if e["n"])
    summe = sum(e["n"] for e in ergebnisse)
    richtig = sum(e["voll_richtig"] for e in ergebnisse)
    return {
        "teilnehmer": teilnehmer,
        "beantwortet": beantwortet,
        "fragen": len(fragen),
        "anteil_richtig": prozent(richtig, summe) if summe else None,
    }


def fragen_aus_json(daten):
    """Import: Liste von Fragen oder {"titel": …, "fragen": […]}. Liefert (titel, fragen, fehler)."""
    titel = None
    if isinstance(daten, dict):
        titel = daten.get("titel") or daten.get("name")
        daten = daten.get("fragen")
    if not isinstance(daten, list) or not daten:
        return None, None, "Die Datei enthält keine Fragen."
    fragen = []
    for i, f in enumerate(daten, start=1):
        if not isinstance(f, dict):
            return None, None, f"Eintrag {i} ist keine Frage."
        sauber, fehler = frage_pruefen(f)
        if fehler:
            return None, None, f"Frage {i}: {fehler}"
        fragen.append(sauber)
    return titel, fragen, None
