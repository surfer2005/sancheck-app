"""Netzwerkadressen des Rechners finden (ohne Zusatzpakete)."""

import ipaddress
import re
import shutil
import socket
import subprocess
import time


def _aus_befehl() -> list:
    """IPv4-Adressen samt Schnittstelle aus `ifconfig` (macOS) bzw. `ip` (Linux)."""
    aus = []
    try:
        if shutil.which("ifconfig"):
            text = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=3).stdout
            schnitt = None
            for zeile in text.splitlines():
                m = re.match(r"^(\S+?):? ", zeile)
                if m and not zeile.startswith(("\t", " ")):
                    schnitt = m.group(1).rstrip(":")
                m = re.search(r"\binet (?:addr:)?(\d+\.\d+\.\d+\.\d+)", zeile)
                if m:
                    aus.append((m.group(1), schnitt or ""))
        elif shutil.which("ip"):
            text = subprocess.run(["ip", "-4", "-o", "addr"], capture_output=True, text=True, timeout=3).stdout
            for zeile in text.splitlines():
                m = re.search(r"^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)", zeile)
                if m:
                    aus.append((m.group(2), m.group(1)))
    except (OSError, subprocess.SubprocessError):
        pass
    return aus


def _ueber_udp():
    """Adresse, über die der Rechner ins Netz gehen würde (es wird nichts gesendet)."""
    for ziel in ("10.255.255.255", "192.168.255.255"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((ziel, 1))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except OSError:
            continue
    return None


def rang(ip: str) -> int:
    """Kleiner = besser geeignet als Adresse für die Handys."""
    a = ipaddress.ip_address(ip)
    if a.is_loopback or a.is_link_local:
        return 9
    if ip.startswith("192.168."):
        return 0
    if ip.startswith("10."):
        return 1
    if a.is_private:
        return 2
    return 5


_zwischen = {"zeit": 0.0, "liste": []}


def adressen(frisch: bool = False) -> list:
    """Liste [{ip, schnittstelle}] aller IPv4-Adressen außer 127.x, beste zuerst (10 s zwischengespeichert)."""
    if not frisch and time.monotonic() - _zwischen["zeit"] < 10:
        return list(_zwischen["liste"])
    gesehen = {}
    for ip, schnitt in _aus_befehl():
        gesehen.setdefault(ip, schnitt)
    udp = _ueber_udp()
    if udp:
        gesehen.setdefault(udp, "")
    # Bewusst kein getaddrinfo(gethostname()): das hängt auf dem Mac teils Sekunden an der mDNS-Auflösung.
    liste = [{"ip": ip, "schnittstelle": s} for ip, s in gesehen.items()
             if not ipaddress.ip_address(ip).is_loopback]
    liste.sort(key=lambda x: (rang(x["ip"]), x["ip"]))
    _zwischen.update(zeit=time.monotonic(), liste=liste)
    return list(liste)


def beste_adresse(einstellung: str = "auto") -> str:
    """Eingestellte Adresse oder – bei „auto“ – die am besten passende."""
    if einstellung and einstellung != "auto":
        return einstellung
    liste = adressen()
    return liste[0]["ip"] if liste else "127.0.0.1"
