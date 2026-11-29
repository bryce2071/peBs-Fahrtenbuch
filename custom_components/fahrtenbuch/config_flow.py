"""Einrichtung und Optionen des Fahrtenbuchs.

Drei Seiten: Fahrzeug (Entitäten der Fahrzeug-Integration), Wallbox (optional, mit evcc) und Orte & Kosten.
Vorhandene Daten in ``<config>/fahrtenbuch/`` werden übernommen.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .const import (
    DOMAIN,
    NAME,
    OPT_ANNAHME_ENTITAET,
    OPT_ANNAHME_L100,
    OPT_AUS,
    OPT_BELEGE,
    OPT_BENZIN_ENTITAET,
    OPT_BENZIN_EUR,
    OPT_FAHRER_AA,
    OPT_FIRMA_NAME,
    OPT_FIRMA_ZONE,
    OPT_HEIM,
    OPT_IMAP,
    OPT_NAME_E,
    OPT_NAME_V,
    OPT_STROM_CT,
    OPT_STROM_ENTITAET,
    PYSCRIPT_DIENSTE,
    STANDARD,
)

_TEXT = TextSelector()
_JA_NEIN = BooleanSelector()
_PREIS_ENTITAET = EntitySelector(EntitySelectorConfig(domain=["input_number", "number", "sensor"]))


def _entitaet(domain: str | list[str]) -> EntitySelector:
    return EntitySelector(EntitySelectorConfig(domain=domain))


def _zahl(minimum: float, maximum: float, schritt: float, einheit: str) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum, max=maximum, step=schritt, mode=NumberSelectorMode.BOX, unit_of_measurement=einheit
        )
    )


# Seite „Fahrzeug“: (Schlüssel, Pflicht, Auswahl)
FAHRZEUG = (
    ("upd", True, _entitaet("sensor")),
    ("odo", True, _entitaet("sensor")),
    ("soc", True, _entitaet("sensor")),
    ("pm", True, _entitaet(["sensor", "binary_sensor", "select"])),
    ("tracker", True, _entitaet("device_tracker")),
    ("cnt", False, _entitaet("sensor")),
    ("cs", False, _entitaet("sensor")),
    ("gun", False, _entitaet("binary_sensor")),
    ("aa", False, _entitaet("binary_sensor")),
)
WALLBOX = (
    ("wb_auto", _entitaet(["sensor", "select", "binary_sensor"])),
    ("wb_zaehler", _entitaet("sensor")),
    ("wb_sitzung", _entitaet("sensor")),
    ("evcc_sonne", _entitaet("sensor")),
    ("evcc_energie", _entitaet("sensor")),
)
ORTE_ENTITAETEN = (OPT_FIRMA_ZONE, OPT_STROM_ENTITAET, OPT_BENZIN_ENTITAET, OPT_ANNAHME_ENTITAET)


def _pyscript_aktiv(hass: HomeAssistant) -> bool:
    return any(hass.services.has_service(*dienst) for dienst in PYSCRIPT_DIENSTE)


def _imap_eintraege(hass: HomeAssistant) -> list[SelectOptionDict]:
    """Einträge der IMAP-Integration (ohne Zugangsdaten – nur Kennung und Titel)."""
    return [
        SelectOptionDict(value=e.entry_id, label=str(e.title or e.entry_id))
        for e in hass.config_entries.async_entries("imap")
    ]


def _vorschlag(werte: dict[str, Any], schluessel: str) -> dict[str, Any]:
    wert = werte.get(schluessel)
    return {"suggested_value": wert} if wert not in (None, "", []) else {}


def _schema_fahrzeug(werte: dict[str, Any]) -> vol.Schema:
    felder: dict[Any, Any] = {
        vol.Required(OPT_NAME_E, default=werte.get(OPT_NAME_E) or STANDARD[OPT_NAME_E]): _TEXT,
        vol.Required(OPT_NAME_V, default=werte.get(OPT_NAME_V) or STANDARD[OPT_NAME_V]): _TEXT,
    }
    for schluessel, pflicht, auswahl in FAHRZEUG:
        if pflicht:
            felder[vol.Required(schluessel, description=_vorschlag(werte, schluessel))] = auswahl
        else:
            felder[vol.Optional(schluessel, description=_vorschlag(werte, schluessel))] = auswahl
    felder[vol.Optional(OPT_FAHRER_AA, description=_vorschlag(werte, OPT_FAHRER_AA))] = _TEXT
    return vol.Schema(felder)


def _schema_wallbox(werte: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(schluessel, description=_vorschlag(werte, schluessel)): auswahl
            for schluessel, auswahl in WALLBOX
        }
    )


def _schema_orte(hass: HomeAssistant, werte: dict[str, Any]) -> vol.Schema:
    felder: dict[Any, Any] = {
        vol.Required(OPT_HEIM, default=list(werte.get(OPT_HEIM) or STANDARD[OPT_HEIM])): EntitySelector(
            EntitySelectorConfig(domain="zone", multiple=True)
        ),
        vol.Optional(OPT_FIRMA_ZONE, description=_vorschlag(werte, OPT_FIRMA_ZONE)): _entitaet("zone"),
        vol.Required(OPT_FIRMA_NAME, default=werte.get(OPT_FIRMA_NAME) or STANDARD[OPT_FIRMA_NAME]): _TEXT,
        vol.Optional(OPT_STROM_ENTITAET, description=_vorschlag(werte, OPT_STROM_ENTITAET)): _PREIS_ENTITAET,
        vol.Required(OPT_STROM_CT, default=float(werte.get(OPT_STROM_CT, STANDARD[OPT_STROM_CT]))): _zahl(
            0, 200, 0.1, "ct/kWh"
        ),
        vol.Optional(OPT_BENZIN_ENTITAET, description=_vorschlag(werte, OPT_BENZIN_ENTITAET)): _PREIS_ENTITAET,
        vol.Required(OPT_BENZIN_EUR, default=float(werte.get(OPT_BENZIN_EUR, STANDARD[OPT_BENZIN_EUR]))): _zahl(
            0, 5, 0.001, "€/l"
        ),
        vol.Optional(OPT_ANNAHME_ENTITAET, description=_vorschlag(werte, OPT_ANNAHME_ENTITAET)): _PREIS_ENTITAET,
        vol.Required(OPT_ANNAHME_L100, default=float(werte.get(OPT_ANNAHME_L100, STANDARD[OPT_ANNAHME_L100]))): _zahl(
            0, 30, 0.1, "l/100 km"
        ),
        vol.Required(OPT_AUS, default=str(werte.get(OPT_AUS) or STANDARD[OPT_AUS])): _TEXT,
        vol.Required(OPT_BELEGE, default=bool(werte.get(OPT_BELEGE, False))): _JA_NEIN,
    }
    imap = _imap_eintraege(hass)
    if imap:
        felder[vol.Optional(OPT_IMAP, description=_vorschlag(werte, OPT_IMAP))] = SelectSelector(
            SelectSelectorConfig(options=imap, mode=SelectSelectorMode.DROPDOWN)
        )
    return vol.Schema(felder)


def _fahrzeug_uebernehmen(eingabe: dict[str, Any]) -> dict[str, Any]:
    daten = {
        OPT_NAME_E: str(eingabe.get(OPT_NAME_E) or "").strip() or STANDARD[OPT_NAME_E],
        OPT_NAME_V: str(eingabe.get(OPT_NAME_V) or "").strip() or STANDARD[OPT_NAME_V],
        OPT_FAHRER_AA: str(eingabe.get(OPT_FAHRER_AA) or "").strip(),
    }
    for schluessel, _pflicht, _auswahl in FAHRZEUG:
        daten[schluessel] = str(eingabe.get(schluessel) or "").strip()
    return daten


def _wallbox_uebernehmen(eingabe: dict[str, Any]) -> dict[str, Any]:
    return {schluessel: str(eingabe.get(schluessel) or "").strip() for schluessel, _auswahl in WALLBOX}


def _orte_pruefen(hass: HomeAssistant, eingabe: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    fehler: dict[str, str] = {}
    heim = [str(z).strip() for z in (eingabe.get(OPT_HEIM) or []) if str(z).strip()]
    if "zone.home" not in heim:
        heim.insert(0, "zone.home")
    daten: dict[str, Any] = {
        OPT_HEIM: heim,
        OPT_FIRMA_NAME: str(eingabe.get(OPT_FIRMA_NAME) or "").strip() or STANDARD[OPT_FIRMA_NAME],
        OPT_STROM_CT: float(eingabe.get(OPT_STROM_CT, STANDARD[OPT_STROM_CT])),
        OPT_BENZIN_EUR: float(eingabe.get(OPT_BENZIN_EUR, STANDARD[OPT_BENZIN_EUR])),
        OPT_ANNAHME_L100: float(eingabe.get(OPT_ANNAHME_L100, STANDARD[OPT_ANNAHME_L100])),
        OPT_AUS: ", ".join(x.strip() for x in str(eingabe.get(OPT_AUS) or "").split(",") if x.strip()),
        OPT_BELEGE: bool(eingabe.get(OPT_BELEGE, False)),
        OPT_IMAP: str(eingabe.get(OPT_IMAP) or "").strip(),
    }
    for schluessel in ORTE_ENTITAETEN:
        daten[schluessel] = str(eingabe.get(schluessel) or "").strip()
    if not daten[OPT_AUS]:
        fehler[OPT_AUS] = "geparkt_leer"
    if daten[OPT_BELEGE] and not _imap_eintraege(hass):
        fehler[OPT_BELEGE] = "keine_imap"
    if daten[OPT_FIRMA_ZONE] and daten[OPT_FIRMA_ZONE] in heim:
        fehler[OPT_FIRMA_ZONE] = "firma_ist_zuhause"
    return daten, fehler


class FahrtenbuchConfigFlow(ConfigFlow, domain=DOMAIN):
    """Einrichtung in drei Schritten."""

    VERSION = 1

    def __init__(self) -> None:
        self._daten: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if _pyscript_aktiv(self.hass):
            errors["base"] = "pyscript_aktiv"
        elif user_input is not None:
            self._daten.update(_fahrzeug_uebernehmen(user_input))
            return await self.async_step_wallbox()
        return self.async_show_form(
            step_id="user", data_schema=_schema_fahrzeug({**STANDARD, **(user_input or {})}), errors=errors
        )

    async def async_step_wallbox(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._daten.update(_wallbox_uebernehmen(user_input))
            return await self.async_step_orte()
        return self.async_show_form(step_id="wallbox", data_schema=_schema_wallbox(self._daten))

    async def async_step_orte(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        werte = {**STANDARD, **self._daten}
        if user_input is not None:
            daten, errors = _orte_pruefen(self.hass, user_input)
            werte.update(daten)
            if not errors:
                self._daten.update(daten)
                return self.async_create_entry(title=NAME, data={}, options={**STANDARD, **self._daten})
        return self.async_show_form(step_id="orte", data_schema=_schema_orte(self.hass, werte), errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return FahrtenbuchOptionsFlow()


class FahrtenbuchOptionsFlow(OptionsFlow):
    """Dieselben drei Seiten mit den aktuellen Werten."""

    def __init__(self) -> None:
        self._daten: dict[str, Any] = {}

    def _werte(self) -> dict[str, Any]:
        return {**STANDARD, **dict(self.config_entry.options), **self._daten}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._daten.update(_fahrzeug_uebernehmen(user_input))
            return await self.async_step_wallbox()
        return self.async_show_form(step_id="init", data_schema=_schema_fahrzeug(self._werte()))

    async def async_step_wallbox(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._daten.update(_wallbox_uebernehmen(user_input))
            return await self.async_step_orte()
        return self.async_show_form(step_id="wallbox", data_schema=_schema_wallbox(self._werte()))

    async def async_step_orte(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        werte = self._werte()
        if user_input is not None:
            daten, errors = _orte_pruefen(self.hass, user_input)
            werte.update(daten)
            if not errors:
                self._daten.update(daten)
                return self.async_create_entry(data=self._werte())
        return self.async_show_form(step_id="orte", data_schema=_schema_orte(self.hass, werte), errors=errors)
