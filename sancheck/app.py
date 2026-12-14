"""Start der App: Mac-Fenster (PySide6 + QtWebEngine) oder nur der Webserver (--ohne-fenster)."""

import argparse
import os
import signal
import sys
import threading
import time
import urllib.request
from pathlib import Path

from . import __version__, netz
from . import server as server_modul
from .speicher import Speicher


def server_mit_ausweichport(sp: Speicher, port: int, gui=None):
    """Startet den Webserver; ist der Port belegt, werden die nächsten 10 versucht. Liefert (Server, Hinweis)."""
    letzter = None
    for p in range(port, port + 11):
        try:
            srv = server_modul.starten(sp, p, gui)
            hinweis = None if p == port else f"Port {port} ist belegt, SANcheck läuft deshalb auf Port {p}."
            return srv, hinweis
        except OSError as e:
            letzter = e
    raise OSError(f"Kein freier Port zwischen {port} und {port + 10}: {letzter}")


def argumente(argv=None):
    a = argparse.ArgumentParser(prog="SANcheck", description="SANcheck – Abstimmung im Unterricht")
    a.add_argument("--ohne-fenster", action="store_true", help="nur den Webserver starten (ohne Mac-Fenster)")
    a.add_argument("--port", type=int, help="Port des Webservers (sonst aus den Einstellungen, Vorgabe 8080)")
    a.add_argument("--daten", help="Ordner für die Datenbank (Vorgabe: ~/Library/Application Support/SANcheck)")
    a.add_argument("--selbsttest", action="store_true", help="Fenster öffnen, Seite laden, prüfen und beenden")
    a.add_argument("--version", action="version", version=f"SANcheck {__version__}")
    # macOS hängt beim Start aus dem Finder manchmal -psn_… an
    return a.parse_known_args(argv)[0]


def main(argv=None):
    args = argumente(argv)
    if args.daten:
        os.environ["SANCHECK_DATEN"] = str(Path(args.daten).expanduser())
    sp = Speicher()
    port = args.port or sp.einstellungen()["port"]
    if args.ohne_fenster:
        return ohne_fenster(sp, port)
    return mit_fenster(sp, port, args.selbsttest)


def ohne_fenster(sp: Speicher, port: int):
    srv, hinweis = server_mit_ausweichport(sp, port)
    p = srv.server_address[1]
    if hinweis:
        print(hinweis)
    print(f"SANcheck {__version__} läuft.")
    print(f"  Lehrer-Oberfläche: http://127.0.0.1:{p}/lehrer  (nur auf diesem Rechner)")
    print(f"  Schülerseite:      http://{netz.beste_adresse(sp.einstellungen()['ip'])}:{p}/")
    print(f"  Datenbank:         {sp.pfad}")
    print("Beenden mit Strg+C.", flush=True)
    stopp = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopp.set())
    try:
        while not stopp.is_set():
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    srv.anhalten()
    return 0


def mit_fenster(sp: Speicher, port: int, selbsttest=False):
    # Qt erst hier laden: für --ohne-fenster und die Tests wird PySide6 nicht gebraucht
    from PySide6.QtCore import QMarginsF, QObject, QTimer, QUrl, Signal
    from PySide6.QtGui import QAction, QKeySequence, QPageLayout, QPageSize
    from PySide6.QtPrintSupport import QPrintDialog, QPrinter
    from PySide6.QtWebEngineCore import QWebEngineDownloadRequest, QWebEngineProfile
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMessageBox

    class Bruecke(QObject):
        """Der Webserver läuft in eigenen Threads; Qt-Signale bringen seine Wünsche sicher ins Fenster."""
        vollbild_sig = Signal(bool)
        drucken_sig = Signal()
        pdf_sig = Signal(str)

        def vollbild(self, an):
            self.vollbild_sig.emit(bool(an))

        def drucken(self):
            self.drucken_sig.emit()

        def pdf(self, name):
            self.pdf_sig.emit(name)

    class Fenster(QMainWindow):
        def __init__(self, url):
            super().__init__()
            self.setWindowTitle("SANcheck")
            self.resize(1280, 840)
            self.ansicht = QWebEngineView(self)
            self.setCentralWidget(self.ansicht)
            self.drucker = None
            profil = self.ansicht.page().profile()
            profil.downloadRequested.connect(self.herunterladen)
            self.ansicht.page().pdfPrintingFinished.connect(self.pdf_fertig)
            self.ansicht.printFinished.connect(self.druck_fertig)
            menue = self.menuBar().addMenu("Ansicht")
            voll = QAction("Vollbild für den Beamer", self)
            voll.setShortcut(QKeySequence("Ctrl+Meta+F" if sys.platform == "darwin" else "F11"))
            voll.triggered.connect(lambda: self.vollbild(not self.isFullScreen()))
            neu = QAction("Neu laden", self)
            neu.setShortcut(QKeySequence.Refresh)
            neu.triggered.connect(self.ansicht.reload)
            menue.addAction(voll)
            menue.addAction(neu)
            self.ansicht.load(QUrl(url))

        def vollbild(self, an):
            if an:
                self.menuBar().hide()
                self.showFullScreen()
            else:
                self.menuBar().show()
                self.showNormal()
            # die Seite blendet die Bedienung aus bzw. wieder ein
            self.ansicht.page().runJavaScript(
                f"document.body.classList.toggle('vollbild', {'true' if an else 'false'})")

        def drucken(self):
            self.drucker = QPrinter(QPrinter.PrinterMode.HighResolution)
            self.drucker.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
            dialog = QPrintDialog(self.drucker, self)
            dialog.setWindowTitle("Auswertung drucken")
            if dialog.exec() == QPrintDialog.DialogCode.Accepted:
                self.ansicht.print(self.drucker)

        def druck_fertig(self, ok):
            if not ok:
                QMessageBox.warning(self, "Drucken", "Das Drucken hat nicht geklappt.")
            self.drucker = None

        def pdf(self, name):
            start = str(Path.home() / "Documents" / name) if (Path.home() / "Documents").is_dir() else str(Path.home() / name)
            pfad, _ = QFileDialog.getSaveFileName(self, "Als PDF speichern", start, "PDF-Dokument (*.pdf)")
            if not pfad:
                return
            if not pfad.lower().endswith(".pdf"):
                pfad += ".pdf"
            layout = QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                 QMarginsF(14, 14, 14, 14), QPageLayout.Unit.Millimeter)
            self.ansicht.page().printToPdf(pfad, layout)

        def pdf_fertig(self, pfad, ok):
            if ok:
                QMessageBox.information(self, "Als PDF speichern", f"Gespeichert:\n{pfad}")
            else:
                QMessageBox.warning(self, "Als PDF speichern", "Das PDF konnte nicht gespeichert werden.")

        def herunterladen(self, anfrage: QWebEngineDownloadRequest):
            ziel = Path.home() / "Documents"
            if not ziel.is_dir():
                ziel = Path.home()
            pfad, _ = QFileDialog.getSaveFileName(self, "Speichern", str(ziel / anfrage.downloadFileName()))
            if not pfad:
                anfrage.cancel()
                return
            anfrage.setDownloadDirectory(str(Path(pfad).parent))
            anfrage.setDownloadFileName(Path(pfad).name)
            anfrage.accept()

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("SANcheck")
    app.setApplicationDisplayName("SANcheck")
    bruecke = Bruecke()
    try:
        srv, hinweis = server_mit_ausweichport(sp, port, gui=bruecke)
    except OSError as e:
        QMessageBox.critical(None, "SANcheck", f"Der Webserver konnte nicht starten:\n{e}")
        return 1
    url = f"http://127.0.0.1:{srv.server_address[1]}/lehrer"
    fenster = Fenster(url)
    bruecke.vollbild_sig.connect(fenster.vollbild)
    bruecke.drucken_sig.connect(fenster.drucken)
    bruecke.pdf_sig.connect(fenster.pdf)
    app.aboutToQuit.connect(srv.anhalten)
    QWebEngineProfile.defaultProfile()  # Profil früh anlegen
    fenster.show()
    if hinweis and not selbsttest:
        QTimer.singleShot(800, lambda: QMessageBox.information(fenster, "SANcheck", hinweis))

    if selbsttest:
        ergebnis = {"code": 2}

        def geladen(ok):
            if not ok:
                print("Selbsttest: Seite nicht geladen", flush=True)
                ergebnis["code"] = 1
                app.quit()
                return

            def titel(t):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/ping", timeout=5) as r:
                        ping = r.status == 200
                except OSError:
                    ping = False
                print(f"Selbsttest: Titel={t!r} Ping={ping}", flush=True)
                ergebnis["code"] = 0 if (t == "SANcheck" and ping) else 1
                app.quit()

            # kurz warten, bis das Skript der Seite den Zustand geholt hat
            QTimer.singleShot(1500, lambda: fenster.ansicht.page().runJavaScript(
                "document.querySelector('#s-adresse').textContent ? document.title : 'ohne Zustand'", titel))

        fenster.ansicht.loadFinished.connect(geladen)
        QTimer.singleShot(90_000, app.quit)
        app.exec()
        print(f"Selbsttest beendet mit {ergebnis['code']}", flush=True)
        return ergebnis["code"]
    return app.exec()
