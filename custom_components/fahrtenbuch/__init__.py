"""Fahrtenbuch mit Verbrauchsermittlung – E-Auto automatisch, Verbrenner per Eingabe beim Tanken.

Aufbau
- E-Auto (automatisch aus den Entitäten der Fahrzeug-Integration, dazu Wallbox und optional evcc):
  Fahrten zwischen zwei Ruhezuständen, Ladungen zuhause (Wallbox) und unterwegs (Ladestecker des Autos),
  Verbrauch ab Steckdose und laut Auto, Kosten nach Netz-/Sonnenstrom und Ladeort.
- Verbrenner: Tankungen von Hand über die Karte, Verbrauch nach der Volltank-Methode, Kostenvergleich.
- Optional: Ladepreise für Ladungen unterwegs aus Laderechnungen im Gmail-Postfach (über die IMAP-Integration).
- Tankbelege: Foto oder PDF an eine Tankung hängen; mit der Integration Paperless-ngx wird er dort abgelegt und
  ausgelesen (Liter, €/l, Betrag) – siehe tankbelege_ablauf.py.
- Entscheidungen für den peBs Assistent: Tankbelege ohne Tankung und Tankzahlungen laut peBs Kontoauszüge ohne
  Eintrag – eintragen oder verwerfen (assistent.py, konto.py).
- Karte ``custom:fahrtenbuch-karte`` (wird automatisch geladen), Sensoren ``sensor.fahrtenbuch`` …
- Daten: ``<config>/fahrtenbuch/`` – dieselben Dateien wie in der früheren Pyscript-Fassung.
"""

from __future__ import annotations

from pathlib import Path

import voluptuous as vol

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ConfigEntryNotReady, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from . import assistent, tankbelege_ablauf
from .belege_ablauf import Ladebelege
from .const import DIENSTE, DOMAIN, KARTE_URL, NUR_ANTWORT, PYSCRIPT_DIENSTE, STATIC_URL
from .kern import FahrtenbuchKern

PLATFORMS = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# Geprüft wird im Kern selbst (wie in der Pyscript-Fassung, die Karte schickt Texte und Zahlen gemischt).
_DIENST_SCHEMA = vol.Schema({}, extra=vol.ALLOW_EXTRA)

type FahrtenbuchConfigEntry = ConfigEntry[FahrtenbuchKern]


def pyscript_fassung_aktiv(hass: HomeAssistant) -> bool:
    """True, solange die frühere Pyscript-Fassung (pyscript/fahrtenbuch.py oder ladebelege.py) läuft."""
    return any(hass.services.has_service(*dienst) for dienst in PYSCRIPT_DIENSTE)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Dienste einmalig anmelden (sie greifen auf den geladenen Eintrag zu)."""

    async def _ausfuehren(call: ServiceCall) -> ServiceResponse:
        kern: FahrtenbuchKern | None = None
        for eintrag in hass.config_entries.async_entries(DOMAIN):
            if eintrag.state is ConfigEntryState.LOADED:
                kern = eintrag.runtime_data
        if kern is None:
            raise ServiceValidationError("Fahrtenbuch ist nicht eingerichtet oder noch nicht geladen.")
        return await kern.async_dienst(call.service, dict(call.data))

    for name in DIENSTE:
        hass.services.async_register(
            DOMAIN,
            name,
            _ausfuehren,
            schema=_DIENST_SCHEMA,
            supports_response=SupportsResponse.ONLY if name in NUR_ANTWORT else SupportsResponse.OPTIONAL,
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: FahrtenbuchConfigEntry) -> bool:
    """Fahrtenbuch laden, Erkennung starten, Karte bereitstellen, Sensoren anlegen."""
    if pyscript_fassung_aktiv(hass):
        raise ConfigEntryNotReady(
            "Die Pyscript-Fassung (pyscript/fahrtenbuch.py, pyscript/ladebelege.py) läuft noch – bitte zuerst entfernen."
        )
    kern = FahrtenbuchKern(hass, entry)
    # Erkennung und Zeitplan wieder abmelden – beim Entladen und falls der Start unten scheitert
    entry.async_on_unload(kern.async_stop)
    await kern.async_start()
    if kern.belege_an:
        kern.belege = Ladebelege(kern)
        entry.async_on_unload(kern.belege.async_stop)
        await kern.belege.async_start()
    kern.tankbelege = tankbelege_ablauf.Tankbelege(kern)
    entry.async_on_unload(kern.tankbelege.async_stop)
    await kern.tankbelege.async_start()
    kern.entscheidungen = assistent.Entscheidungen(kern)
    await kern.entscheidungen.async_start()
    entry.runtime_data = kern
    entry.async_on_unload(lambda: _frontend_abmelden(hass))
    await _frontend_anmelden(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_optionen_geaendert))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: FahrtenbuchConfigEntry) -> bool:
    """Entladen (z. B. nach geänderten Optionen)."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _optionen_geaendert(hass: HomeAssistant, entry: FahrtenbuchConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def _frontend_anmelden(hass: HomeAssistant) -> None:
    """Karte ausliefern und auf allen Dashboards laden (keine Dashboard-Ressource nötig)."""
    merker = hass.data.setdefault(DOMAIN, {})
    if not merker.get("statisch"):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "frontend"), True)]
        )
        merker["statisch"] = True
    if not merker.get("ansichten"):
        # Tankbelege hochladen, ansehen, Stand abfragen (nur angemeldet; lassen sich nicht wieder abmelden)
        tankbelege_ablauf.ansichten_anmelden(hass)
        merker["ansichten"] = True
    frontend.add_extra_js_url(hass, KARTE_URL)
    merker["karte"] = True


def _frontend_abmelden(hass: HomeAssistant) -> None:
    merker = hass.data.setdefault(DOMAIN, {})
    if merker.pop("karte", False):
        frontend.remove_extra_js_url(hass, KARTE_URL)
