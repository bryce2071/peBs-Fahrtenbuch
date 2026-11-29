"""Einrichtung und Optionen: drei Seiten, Prüfungen, nichts Geheimes in den Optionen."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import ha_attrappe
from conftest import OPTIONEN

from custom_components.fahrtenbuch.config_flow import FahrtenbuchConfigFlow, FahrtenbuchOptionsFlow
from custom_components.fahrtenbuch.const import STANDARD

FAHRZEUG = {
    k: OPTIONEN[k] for k in ("name_e", "name_v", "upd", "odo", "soc", "pm", "tracker", "cnt", "gun", "fahrer_aa")
}
WALLBOX = {"wb_auto": "sensor.wallbox_auto", "wb_zaehler": "sensor.wallbox_zaehler"}
ORTE = {
    "heim_zonen": ["zone.zuhause"],
    "firma_zone": "zone.arbeit",
    "firma_name": "Werk",
    "strompreis_ct": 31.5,
    "benzinpreis_eur": 1.7,
    "annahme_l100": 7.5,
    "geparkt": "Off, Accessory",
    "ladebelege": False,
}


def felder(form: dict[str, Any]) -> set[str]:
    return {str(f) for f in form["data_schema"].schema}


async def test_einrichtung_in_drei_schritten(hass: ha_attrappe.FakeHass) -> None:
    flow = FahrtenbuchConfigFlow()
    flow.hass = hass
    form = await flow.async_step_user()
    assert form["step_id"] == "user" and {"upd", "odo", "tracker", "name_e"} <= felder(form)
    form = await flow.async_step_user(FAHRZEUG)
    assert form["step_id"] == "wallbox"
    form = await flow.async_step_wallbox(WALLBOX)
    assert form["step_id"] == "orte" and "imap_eintrag" not in felder(form)
    fertig = await flow.async_step_orte(ORTE)
    assert fertig["type"] == "create_entry" and fertig["title"] == "Fahrtenbuch"
    opt = fertig["options"]
    assert opt["heim_zonen"] == ["zone.home", "zone.zuhause"]  # zone.home immer dabei
    assert opt["cs"] == "" and opt["aa"] == "" and opt["evcc_sonne"] == ""  # leer gelassen
    assert opt["upd"] == "sensor.auto_letzte_abfrage" and opt["wb_zaehler"] == "sensor.wallbox_zaehler"
    assert opt["strompreis_ct"] == 31.5 and opt["geparkt"] == "Off, Accessory"
    assert set(STANDARD) <= set(opt)


async def test_pruefungen_auf_der_seite_orte(hass: ha_attrappe.FakeHass) -> None:
    flow = FahrtenbuchConfigFlow()
    flow.hass = hass
    await flow.async_step_user(FAHRZEUG)
    await flow.async_step_wallbox({})
    form = await flow.async_step_orte({**ORTE, "geparkt": " , ", "ladebelege": True, "firma_zone": "zone.home"})
    assert form["type"] == "form"
    assert form["errors"] == {"geparkt": "geparkt_leer", "ladebelege": "keine_imap", "firma_zone": "firma_ist_zuhause"}


async def test_imap_auswahl_ohne_zugangsdaten(hass: ha_attrappe.FakeHass) -> None:
    hass.config_entries.liste.append(
        SimpleNamespace(domain="imap", entry_id="imap1", title="Postfach", data={"password": "x"})
    )
    flow = FahrtenbuchConfigFlow()
    flow.hass = hass
    await flow.async_step_user(FAHRZEUG)
    form = await flow.async_step_wallbox({})
    auswahl = [v for k, v in form["data_schema"].schema.items() if str(k) == "imap_eintrag"][0]
    assert auswahl.konfig["options"] == [{"value": "imap1", "label": "Postfach"}]
    fertig = await flow.async_step_orte({**ORTE, "ladebelege": True, "imap_eintrag": "imap1"})
    assert fertig["options"]["ladebelege"] is True and fertig["options"]["imap_eintrag"] == "imap1"
    assert "x" not in str(fertig["options"].values())


async def test_pyscript_fassung_wird_gemeldet(hass: ha_attrappe.FakeHass) -> None:
    hass.services.vorhanden.add(("pyscript", "fahrtenbuch_liste"))
    flow = FahrtenbuchConfigFlow()
    flow.hass = hass
    form = await flow.async_step_user(FAHRZEUG)
    assert form["errors"] == {"base": "pyscript_aktiv"}


async def test_optionen_aendern_und_leeren(hass: ha_attrappe.FakeHass) -> None:
    flow = FahrtenbuchOptionsFlow()
    flow.hass = hass
    flow.config_entry = ha_attrappe.ConfigEntry(hass, dict(OPTIONEN))
    form = await flow.async_step_init()
    assert form["step_id"] == "init"
    await flow.async_step_init({**FAHRZEUG, "name_e": "Neu"})
    await flow.async_step_wallbox({"wb_auto": "sensor.wallbox_auto"})  # restliche Wallbox-Felder geleert
    fertig = await flow.async_step_orte(ORTE)
    daten = fertig["data"]
    assert daten["name_e"] == "Neu" and daten["wb_zaehler"] == "" and daten["firma_name"] == "Werk"
    assert daten["aa"] == ""  # im Fahrzeug-Schritt nicht mehr angegeben
