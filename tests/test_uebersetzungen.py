"""Passen Texte, Dienste, Dialoge, Versionen und Karte zusammen?"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
from typing import Any

import ha_attrappe
import yaml

from custom_components.fahrtenbuch import const
from custom_components.fahrtenbuch.config_flow import FahrtenbuchConfigFlow, FahrtenbuchOptionsFlow

WURZEL = Path(__file__).resolve().parents[1]
ORDNER = WURZEL / "custom_components" / "fahrtenbuch"
DE = json.loads((ORDNER / "translations" / "de.json").read_text(encoding="utf-8"))
EN = json.loads((ORDNER / "translations" / "en.json").read_text(encoding="utf-8"))
DIENSTE = yaml.safe_load((ORDNER / "services.yaml").read_text(encoding="utf-8"))
MANIFEST = json.loads((ORDNER / "manifest.json").read_text(encoding="utf-8"))
QUELLTEXT = "\n".join(p.read_text(encoding="utf-8") for p in ORDNER.glob("*.py"))


def schluessel(baum: Any, pfad: str = "") -> set[str]:
    if not isinstance(baum, dict):
        return {pfad}
    ergebnis: set[str] = set()
    for name, wert in baum.items():
        ergebnis |= schluessel(wert, f"{pfad}/{name}")
    return ergebnis


def test_deutsch_und_englisch_gleich_aufgebaut() -> None:
    assert schluessel(DE) == schluessel(EN)


def test_dienste_vollstaendig_beschrieben() -> None:
    assert set(DIENSTE) == set(const.DIENSTE)
    for sprache in (DE, EN):
        assert set(sprache["services"]) == set(const.DIENSTE)
        for name, eintrag in DIENSTE.items():
            felder = set((eintrag or {}).get("fields", {}))
            text = sprache["services"][name]
            assert text["name"] and text["description"]
            assert set(text.get("fields", {})) == felder, name
            for feld in felder:
                assert text["fields"][feld]["name"] and text["fields"][feld]["description"], (name, feld)


def test_dialoge_uebersetzt(tmp_path: Path) -> None:
    hass = ha_attrappe.FakeHass(str(tmp_path))
    hass.config_entries.liste.append(type("Imap", (), {"domain": "imap", "entry_id": "i", "title": "P", "data": {}})())

    async def formulare() -> dict[tuple[str, str], Any]:
        flow = FahrtenbuchConfigFlow()
        flow.hass = hass
        aus = {("config", "user"): await flow.async_step_user()}
        aus[("config", "wallbox")] = await flow.async_step_user({"upd": "sensor.a"})
        aus[("config", "orte")] = await flow.async_step_wallbox({})
        optionen = FahrtenbuchOptionsFlow()
        optionen.hass = hass
        optionen.config_entry = ha_attrappe.ConfigEntry(hass, {})
        aus[("options", "init")] = await optionen.async_step_init()
        aus[("options", "wallbox")] = await optionen.async_step_init({"upd": "sensor.a"})
        aus[("options", "orte")] = await optionen.async_step_wallbox({})
        return aus

    for (art, schritt), formular in asyncio.run(formulare()).items():
        assert formular["step_id"] == schritt
        felder = {str(feld) for feld in formular["data_schema"].schema}
        for sprache in (DE, EN):
            eintrag = sprache[art]["step"][schritt]
            assert set(eintrag["data"]) == felder, (art, schritt)
            assert set(eintrag["data_description"]) == felder, (art, schritt)
            assert eintrag["title"] and eintrag["description"]


def test_fehler_uebersetzt() -> None:
    fehler = set(re.findall(r'"(pyscript_aktiv|geparkt_leer|keine_imap|firma_ist_zuhause)"', QUELLTEXT))
    assert fehler == {"pyscript_aktiv", "geparkt_leer", "keine_imap", "firma_ist_zuhause"}
    for sprache in (DE, EN):
        assert fehler <= set(sprache["config"]["error"])
        assert fehler <= set(sprache["options"]["error"])
        assert "single_instance_allowed" in sprache["config"]["abort"]


def test_versionen_gleich() -> None:
    karte = (ORDNER / "frontend" / const.KARTE_DATEI).read_text(encoding="utf-8")
    assert MANIFEST["version"] == const.VERSION
    assert f'const FBK_VERSION = "{const.VERSION}";' in karte
    assert MANIFEST["domain"] == const.DOMAIN and MANIFEST["single_config_entry"] is True
