# SANcheck

Abstimmung im Unterricht nach dem Vorbild von Mentimeter – für die DRK-Sanitätsausbildung.
Die Lehrkraft zeigt am Beamer eine Frage, die Schülerinnen und Schüler scannen zwei QR-Codes
und kreuzen am Handy an. **Ohne Internet, ohne Server, ohne Anmeldung, ohne Namen.**

Alles läuft auf dem MacBook der Lehrkraft. Die Handys verbinden sich über einen eigenen
Access Point im Raum mit dem MacBook.

```
Handys  ──WLAN──▶  Access Point  ──Kabel──▶  MacBook (SANcheck)  ──HDMI──▶  Beamer
```

Startbestand: der Fragensatz **„SANcheck · 1. Minute“** mit 83 Fragen (mehrere Antworten können richtig sein).

## Herunterladen und installieren

1. Unter **Releases** die neueste `SANcheck-macOS-….dmg` (oder `.zip`) laden. Die App läuft auf Macs mit Apple-Chip (M1–M4).
2. DMG öffnen und **SANcheck** in den Ordner **Programme** ziehen (bei der ZIP: entpacken und verschieben).
3. **Erstes Öffnen:** Die App ist nur „ad hoc“ signiert, nicht bei Apple beglaubigt. Deshalb im Finder
   **Rechtsklick auf SANcheck → Öffnen → Öffnen**. Danach startet sie normal per Doppelklick.
   Falls macOS trotzdem blockiert: Systemeinstellungen → Datenschutz & Sicherheit → unten „Trotzdem öffnen“.
4. Fragt macOS, ob SANcheck **eingehende Netzwerkverbindungen** annehmen darf bzw. auf das **lokale Netzwerk**
   zugreifen darf: **Erlauben**. Sonst erreichen die Handys das MacBook nicht.
   Nach einem Update fragt macOS möglicherweise erneut (neue Signatur).

## Access Point einrichten (einmalig)

Ein beliebiger WLAN-Access-Point (oder ein WLAN-Router ohne Internetanschluss) genügt.

- **WLAN-Name (SSID): `SANcheck`**, Verschlüsselung WPA2/WPA3 mit Kennwort (8 bis 63 Zeichen).
  Name und Kennwort trägt man in SANcheck unter *Einstellungen* genauso ein – daraus entsteht der WLAN-QR-Code.
- **Client-Isolation (AP-Isolation, „Gäste voneinander trennen“) ausschalten.** Sonst können die Handys das MacBook nicht erreichen.
- **MacBook per Netzwerkkabel** an den Access Point/Router anschließen (USB-C-Netzwerkadapter). Das WLAN des MacBooks
  kann dabei ausbleiben oder mit einem anderen Netz verbunden sein.
- **Feste IP-Adresse fürs MacBook:** im Router eine **DHCP-Reservierung** für die MAC-Adresse des Kabeladapters anlegen
  (z. B. `192.168.50.10`). Dann stimmt der QR-Code jedes Mal. In SANcheck unter *Einstellungen → Adresse des MacBooks*
  diese Adresse wählen (oder „Automatisch“ lassen).
- Kein Internet nötig. Rechnen mit 30 bis 50 Handys je Access Point; SANcheck selbst ist für 60 Handys gleichzeitig getestet.
- Port: Vorgabe **8080** (änderbar unter *Einstellungen*, gilt nach dem nächsten Start).

## Ablauf im Unterricht

1. MacBook per Kabel am Access Point, Beamer per HDMI. **SANcheck starten.**
2. Reiter **Beamer**: die Startseite zeigt groß zwei QR-Codes:
   - **① Ins WLAN** – das Handy verbindet sich nach dem Scannen selbst mit „SANcheck“.
   - **② Zur Umfrage** – öffnet die Seite `http://<IP des MacBooks>:8080/` im Browser.
   Meldet ein Handy „Kein Internet“: verbunden bleiben (Android fragt nach – „Ja“). Handys, die nur über mobile
   Daten online sind, erreichen das MacBook nicht.
3. **Taste F** schaltet den Beamer in den Vollbildmodus, **Esc** zurück. Pfeiltasten ← → blättern.
4. Fragensatz wählen, **„Umfrage starten“**. Die Handys zeigen sofort die erste Frage.
5. Steuerung unter der Frage: **Zurück / Nächste Frage**, **Ergebnis verbergen/aufdecken**, **Lösung zeigen**
   (richtige Antworten grün, „Alles richtig angekreuzt: x von y“), **Abstimmung schließen/öffnen**,
   **QR-Codes zeigen** (für Nachzügler), **Umfrage beenden**.
6. Am Handy: alle richtigen Antworten ankreuzen, **„Antwort abschicken“**. Solange die Frage offen ist,
   lässt sich die Antwort ändern. Jede Antwort zählt einmal je Handy und Frage.
7. **Umfrage beenden** → **Auswertung** (Druckblatt): **Drucken** oder **Als PDF speichern**.
   Frühere Auswertungen stehen unter *Frühere Umfragen* (einzeln löschbar).

## Fragen verwalten

Reiter **Fragen**: mehrere Fragensätze, Fragen anlegen, bearbeiten, löschen und umsortieren (↑ ↓),
je Frage 2 bis 6 Antworten mit Häkchen „richtig“. **Exportieren/Importieren** als JSON-Datei:

```json
{"titel": "SANcheck · 1. Minute",
 "fragen": [{"nr": "1.1", "text": "…", "antworten": ["…", "…"], "richtig": [1, 2]}]}
```

`richtig` enthält die Nummern der richtigen Antworten, gezählt ab 0 (0 = A, 1 = B …).
Eine reine Liste von Fragen wird ebenfalls angenommen.

## Datenschutz

- Die Schülerinnen und Schüler melden sich nicht an und geben keinen Namen ein.
- Jedes Handy erzeugt eine **zufällige Kennung** (im Browser gespeichert), nur damit jede Antwort einmal zählt
  und geändert werden kann.
- **Beim „Umfrage beenden“ werden alle einzelnen Stimmen (Kennung + Antwort) gelöscht.** Gespeichert bleibt nur,
  wie oft jede Antwort gewählt wurde. Diese Ergebnisse lassen sich unter *Frühere Umfragen* löschen.
- Alle Daten bleiben auf dem MacBook: `~/Library/Application Support/SANcheck/sancheck.sqlite`.
  Nichts geht ins Internet; Schriften und QR-Codes sind in der App enthalten.
- Die Lehrer-Oberfläche (`/lehrer`) ist nur auf dem MacBook selbst erreichbar, nicht von den Handys aus.
- Es werden keine Zugriffsprotokolle geschrieben.

## Für Entwickler

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/python start.py                      # Mac-Fenster
.venv/bin/python start.py --ohne-fenster       # nur Webserver, Lehrer-Oberfläche unter http://127.0.0.1:8080/lehrer
.venv/bin/python -m pytest -q tests            # Tests der Logik, Datenhaltung und des Webservers
.venv/bin/python werkzeuge/last_test.py        # 60 simulierte Handys
```

Weitere Schalter: `--port`, `--daten <Ordner>`, `--selbsttest` (Fenster öffnen, Seite prüfen, beenden).

Aufbau: Python 3 + PySide6 (QtWebEngine) zeigt die Lehrer-Oberfläche; ein eingebauter Webserver
(`http.server`, Server-Sent Events für die Live-Anzeige, Rückfall auf Abfrage alle 2 s) liefert Lehrer- und
Schülerseite; SQLite speichert Fragen, Einstellungen und Ergebnisse; `segno` zeichnet die QR-Codes.

**Neue Version veröffentlichen:** Version in `sancheck/__init__.py` erhöhen, committen, Tag `vX.Y.Z` setzen und pushen.
GitHub Actions testet, baut die App für macOS (Apple Silicon), signiert sie ad hoc, prüft sie mit `--selbsttest`
und hängt DMG und ZIP an das Release.

Schriften: Inter und Space Grotesk (SIL Open Font License, siehe `sancheck/web/schriften/`).
