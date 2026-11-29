"""Gemeinsame Hilfen: Attrappen laden, Home Assistant mit Fahrzeug, Wallbox und Zonen aufbauen, Dienste aufrufen."""

from __future__ import annotations

import asyncio
from datetime import datetime
import inspect
import json
import os
from pathlib import Path
import sys
import time
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ha_attrappe  # noqa: E402

ha_attrappe.installieren()

# Ortszeit wie in Home Assistant (die Logik rechnet mit der Zeitzone des Systems)
os.environ["TZ"] = "Europe/Berlin"
time.tzset()

from custom_components.fahrtenbuch import logik  # noqa: E402

HEIM = (52.0, 10.0)
ARBEIT = (52.05, 10.1)

# Rollen → Entitäten (frei erfunden)
OPTIONEN: dict[str, Any] = {
    "name_e": "Stromer",
    "name_v": "Benziner",
    "upd": "sensor.auto_letzte_abfrage",
    "odo": "sensor.auto_km",
    "soc": "sensor.auto_akku",
    "pm": "sensor.auto_zuendung",
    "tracker": "device_tracker.auto",
    "cnt": "sensor.auto_verbrauch_seit_laden",
    "cs": "sensor.auto_ladestatus",
    "gun": "binary_sensor.auto_stecker",
    "aa": "binary_sensor.handy_android_auto",
    "fahrer_aa": "Anna",
    "wb_auto": "sensor.wallbox_auto",
    "wb_zaehler": "sensor.wallbox_zaehler",
    "wb_sitzung": "sensor.wallbox_sitzung",
    "evcc_sonne": "sensor.evcc_sonne",
    "evcc_energie": "sensor.evcc_energie",
    "heim_zonen": ["zone.home"],
    "firma_zone": "zone.arbeit",
    "firma_name": "Werk",
    "strompreis_entitaet": "input_number.strompreis",
    "strompreis_ct": 30.0,
    "benzinpreis_entitaet": "input_number.benzinpreis",
    "benzinpreis_eur": 1.8,
    "annahme_entitaet": "input_number.verbrauch_benziner",
    "annahme_l100": 0.0,
    "geparkt": "Off, Accessory, off",
    "ladebelege": False,
    "imap_eintrag": "",
}


@pytest.hookimpl(tryfirst=True)
def pytest_pyfunc_call(pyfuncitem: pytest.Function) -> bool | None:
    """async-Tests ohne Zusatzpaket: jeweils in einer eigenen Ereignisschleife ausführen."""
    if inspect.iscoroutinefunction(pyfuncitem.obj):
        argumente = {name: pyfuncitem.funcargs[name] for name in pyfuncitem._fixtureinfo.argnames}
        asyncio.run(pyfuncitem.obj(**argumente))
        return True
    return None


def ortszeit(tag: int, stunde: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, tag, stunde, minute, tzinfo=ha_attrappe.ZEITZONE)


@pytest.fixture(autouse=True)
def _zuruecksetzen(monkeypatch: pytest.MonkeyPatch) -> None:
    ha_attrappe.UHR.stellen(ortszeit(23, 9))
    monkeypatch.setattr(logik, "_jetzt", ha_attrappe.UHR.now)
    logik._DB.clear()
    logik._Z.clear()
    ha_attrappe.SITZUNG.aufrufe.clear()
    ha_attrappe.SITZUNG.antworten.clear()
    ha_attrappe.VERLAUF.daten.clear()
    ha_attrappe.VERLAUF.aufrufe.clear()
    ha_attrappe.RestoreDaten.last_states = {}


def grundzustand(hass: ha_attrappe.FakeHass) -> None:
    """Zonen, Preise und ein geparktes Auto zuhause."""
    s = hass.states
    s.setzen("zone.home", "0", {"latitude": HEIM[0], "longitude": HEIM[1], "radius": 100, "friendly_name": "Home"})
    s.setzen(
        "zone.arbeit", "0", {"latitude": ARBEIT[0], "longitude": ARBEIT[1], "radius": 150, "friendly_name": "Arbeit"}
    )
    s.setzen("input_number.strompreis", "32", {"friendly_name": "Strompreis"})
    s.setzen("input_number.benzinpreis", "1.75", {"friendly_name": "Benzinpreis"})
    s.setzen("input_number.verbrauch_benziner", "8", {"friendly_name": "Verbrauch Benziner"})
    s.setzen("sensor.auto_letzte_abfrage", "2026-11-23T07:00:00+00:00")
    s.setzen("sensor.auto_km", "10000", {"unit_of_measurement": "km"})
    s.setzen("sensor.auto_akku", "80", {"unit_of_measurement": "%"})
    s.setzen("sensor.auto_zuendung", "Off")
    s.setzen("device_tracker.auto", "home", {"latitude": HEIM[0], "longitude": HEIM[1], "in_zones": ["zone.home"]})
    s.setzen("sensor.auto_verbrauch_seit_laden", "1.0", {"unit_of_measurement": "kWh"})
    s.setzen("sensor.auto_ladestatus", "Not charging")
    s.setzen("binary_sensor.auto_stecker", "off")
    s.setzen("binary_sensor.handy_android_auto", "off")
    s.setzen("sensor.wallbox_auto", "no car")
    s.setzen("sensor.wallbox_zaehler", "1000.0", {"unit_of_measurement": "kWh"})
    s.setzen("sensor.wallbox_sitzung", "0", {"unit_of_measurement": "kWh"})
    s.setzen("sensor.evcc_sonne", "0", {"unit_of_measurement": "%"})
    s.setzen("sensor.evcc_energie", "0", {"unit_of_measurement": "kWh"})


@pytest.fixture
def hass(tmp_path: Path) -> ha_attrappe.FakeHass:
    h = ha_attrappe.FakeHass(str(tmp_path))
    grundzustand(h)
    return h


def datei_schreiben(hass: ha_attrappe.FakeHass, name: str, inhalt: Any) -> str:
    pfad = hass.config.path("fahrtenbuch", name)
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, "w", encoding="utf-8") as datei:
        datei.write(inhalt if isinstance(inhalt, str) else json.dumps(inhalt, ensure_ascii=False))
    return pfad


def datei_lesen(hass: ha_attrappe.FakeHass, name: str = "fahrtenbuch.json") -> Any:
    with open(hass.config.path("fahrtenbuch", name), encoding="utf-8") as datei:
        return json.load(datei)


def leeres_buch() -> dict[str, Any]:
    return {
        "version": 1,
        "angelegt": "2026-11-01T10:00:00+01:00",
        "fahrten": [],
        "ladungen": [],
        "tankungen": [],
        "orte": [],
        "zonenpreise": {"zone.arbeit": 0.0},
        "geo": {},
        "einstellungen": {"sonne_eur_kwh": 0.08, "adressen_osm": False},
        "aenderung": 5,
    }


async def einrichten(hass: ha_attrappe.FakeHass, **aenderungen: Any) -> ha_attrappe.ConfigEntry:
    """Integration wie Home Assistant einrichten und starten."""
    from custom_components import fahrtenbuch  # noqa: PLC0415

    if not hass.services.registriert:
        assert await fahrtenbuch.async_setup(hass, {}) is True
    entry = ha_attrappe.ConfigEntry(hass, {**OPTIONEN, **aenderungen})
    hass.config_entries.liste.append(entry)
    assert await fahrtenbuch.async_setup_entry(hass, entry) is True
    entry.state = ha_attrappe.ConfigEntryState.LOADED
    return entry


async def dienst(hass: ha_attrappe.FakeHass, dienstname: str, /, **daten: Any) -> Any:
    return await hass.services.async_call("fahrtenbuch", dienstname, daten, blocking=True, return_response=True)


def zustand(hass: ha_attrappe.FakeHass, entity_id: str = "sensor.fahrtenbuch") -> ha_attrappe.State:
    z = hass.states.get(entity_id)
    assert z is not None, entity_id
    return z
