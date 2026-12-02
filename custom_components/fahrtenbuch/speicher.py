"""Dateizugriffe des Fahrtenbuchs (blockierend, laufen über ``hass.async_add_executor_job``).

Gleiche Dateien und gleiches Format wie die frühere Pyscript-Fassung:
- ``<config>/fahrtenbuch/fahrtenbuch.json`` – Fahrten, Ladungen, Tankungen, Orte, Preise, Einstellungen
- ``<config>/fahrtenbuch/sicherung-JJJJ-MM-TT.json`` – Sicherung beim ersten Speichern eines Tages (14 Tage)
- ``<config>/fahrtenbuch/zustand.json`` – Erkennungszustand
- ``<config>/fahrtenbuch/ladebelege.json`` – schon gelesene Laderechnungen
- ``<config>/fahrtenbuch/ladebelege_status.json`` – Vorschläge, offene Ladungen, zuletzt eingetragen
- ``<config>/fahrtenbuch/tankbelege.json`` und ``belege/`` – Tankbelege (Fotos, PDFs) und ihr Stand
"""

from __future__ import annotations

import contextlib
import glob
import json
import os
from typing import Any


def datei_lesen(pfad: str) -> dict[str, Any]:
    """{"daten": …} bzw. {"fehlt": True} oder {"defekt": Grund}."""
    if not os.path.exists(pfad):
        return {"fehlt": True}
    try:
        with open(pfad, encoding="utf-8") as datei:
            daten = json.load(datei)
        if not isinstance(daten, dict):
            raise ValueError("kein JSON-Objekt")
    except (OSError, ValueError) as err:
        return {"defekt": str(err)[:200]}
    return {"daten": daten}


def json_lesen(pfad: str) -> dict[str, Any]:
    """Kleine Hilfsdatei lesen; fehlt sie oder ist sie unlesbar: {}."""
    try:
        with open(pfad, encoding="utf-8") as datei:
            daten = json.load(datei)
    except (OSError, ValueError):
        return {}
    return daten if isinstance(daten, dict) else {}


def _atomar(pfad: str, text: str) -> None:
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    tmp = pfad + ".tmp"
    with open(tmp, "w", encoding="utf-8") as datei:
        datei.write(text)
        datei.flush()
        os.fsync(datei.fileno())
    os.replace(tmp, pfad)


def daten_schreiben_einfach(pfad: str, text: str) -> None:
    """Hilfsdatei atomar schreiben (Text wird vorher in Home Assistant erzeugt)."""
    _atomar(pfad, text)


def daten_schreiben(pfad: str, text: str, sicherung: str, seq: int, zustand: dict[str, Any]) -> bool:
    """Schreibt atomar (ein älterer Stand überschreibt nie einen neueren). Gibt es die Sicherung des Tages
    noch nicht, wird sie mit demselben Inhalt angelegt; ältere als die neuesten 14 werden gelöscht."""
    with zustand["lock"]:
        if seq < zustand.get("geschrieben", 0):
            return False
        _atomar(pfad, text)
        zustand["geschrieben"] = seq
        if sicherung:
            ordner = os.path.dirname(pfad)
            ziel = os.path.join(ordner, sicherung)
            if not os.path.exists(ziel):
                with open(ziel, "w", encoding="utf-8") as datei:
                    datei.write(text)
            alte = sorted(d for d in os.listdir(ordner) if d.startswith("sicherung-") and d.endswith(".json"))
            for d in alte[: -zustand.get("anzahl", 14)]:
                with contextlib.suppress(OSError):
                    os.remove(os.path.join(ordner, d))
        return True


def defekt_beiseite(pfad: str, zeit: str) -> bool:
    """Legt eine nicht lesbare Datei als ``….defekt-<zeit>`` beiseite."""
    try:
        os.replace(pfad, f"{pfad}.defekt-{zeit}")
    except OSError:
        return False
    return True


def datei_schreiben(pfad: str, inhalt: bytes) -> None:
    """Binärdatei (Tankbeleg) atomar schreiben."""
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    tmp = pfad + ".tmp"
    with open(tmp, "wb") as datei:
        datei.write(inhalt)
        datei.flush()
        os.fsync(datei.fileno())
    os.replace(tmp, pfad)


def datei_lesen_bytes(pfad: str) -> bytes | None:
    try:
        with open(pfad, "rb") as datei:
            return datei.read()
    except OSError:
        return None


def datei_loeschen(pfad: str) -> None:
    with contextlib.suppress(OSError):
        os.remove(pfad)


def letzte_sicherung(ordner: str) -> dict[str, Any]:
    """Neueste lesbare Sicherung: {"daten": …, "datei": Name} oder {}."""
    for pfad in sorted(glob.glob(os.path.join(ordner, "sicherung-*.json")), reverse=True):
        try:
            with open(pfad, encoding="utf-8") as datei:
                daten = json.load(datei)
        except (OSError, ValueError):
            continue
        if isinstance(daten, dict):
            return {"daten": daten, "datei": os.path.basename(pfad)}
    return {}
