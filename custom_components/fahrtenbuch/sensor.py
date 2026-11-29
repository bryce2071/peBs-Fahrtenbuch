"""Sensoren des Fahrtenbuchs (gleiche Entitäts-IDs wie die frühere Pyscript-Fassung).

- ``sensor.fahrtenbuch``: Kurzüberblick als Text, Attribute version (die Karte lädt bei Änderung neu), monat, gesamt,
  letzte_30_tage, offen, fahrten, ladungen, tankungen, kalibrierung, letzte_fahrt, stand, namen, annahme_l100
- ``sensor.fahrtenbuch_<e-auto>_verbrauch`` (kWh/100 km ab Steckdose, 30 Tage) und ``…_kosten`` (€/100 km)
- ``sensor.fahrtenbuch_<verbrenner>_verbrauch`` (l/100 km) und ``…_kosten`` (€/100 km)
- ``sensor.ladebelege`` (nur mit Laderechnungen): Zahl der Vorschläge, Attribut md mit dem Text für das Dashboard
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import slugify

from .const import BELEGE_SENSOR, DOMAIN, NAME, SENSOR, SIGNAL_AKTUALISIERT, VERSION
from .kern import FahrtenbuchKern


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    kern: FahrtenbuchKern = entry.runtime_data
    e = slugify(kern.name_e) or "e_auto"
    v = slugify(kern.name_v) or "verbrenner"
    sensoren: list[SensorEntity] = [
        FahrtenbuchSensor(kern, entry, "haupt", SENSOR, None, None, "mdi:book-open-variant"),
        FahrtenbuchSensor(
            kern,
            entry,
            "e_verbrauch",
            f"sensor.fahrtenbuch_{e}_verbrauch",
            f"{kern.name_e} Verbrauch (ab Steckdose, 30 Tage)",
            "kWh/100km",
            "mdi:ev-station",
        ),
        FahrtenbuchSensor(
            kern,
            entry,
            "e_kosten",
            f"sensor.fahrtenbuch_{e}_kosten",
            f"{kern.name_e} Kosten je 100 km (30 Tage)",
            "€/100km",
            "mdi:cash",
        ),
        FahrtenbuchSensor(
            kern,
            entry,
            "v_verbrauch",
            f"sensor.fahrtenbuch_{v}_verbrauch",
            f"{kern.name_v} Verbrauch",
            "l/100km",
            "mdi:gas-station",
        ),
        FahrtenbuchSensor(
            kern,
            entry,
            "v_kosten",
            f"sensor.fahrtenbuch_{v}_kosten",
            f"{kern.name_v} Kosten je 100 km",
            "€/100km",
            "mdi:cash",
        ),
    ]
    if kern.belege is not None:
        sensoren.append(LadebelegeSensor(kern, entry))
    # Die Zustände der früheren Pyscript-Fassung haben keinen Registry-Eintrag. Ohne Aufräumen
    # bekämen die neuen Entitäten sonst andere IDs (…_2).
    registry = er.async_get(hass)
    for sensor in sensoren:
        eid = sensor.entity_id
        if eid and registry.async_get(eid) is None and hass.states.get(eid) is not None:
            hass.states.async_remove(eid)
    async_add_entities(sensoren)


def _geraet(entry: ConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=NAME,
        manufacturer=NAME,
        model="Fahrtenbuch mit Verbrauchsermittlung",
        entry_type=DeviceEntryType.SERVICE,
        sw_version=VERSION,
    )


class _Basis(SensorEntity):
    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, kern: FahrtenbuchKern, entry: ConfigEntry) -> None:
        self._kern = kern
        self._attr_device_info = _geraet(entry)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_AKTUALISIERT, self._aktualisiert))

    @callback
    def _aktualisiert(self) -> None:
        self.async_write_ha_state()


class FahrtenbuchSensor(_Basis):
    """Kennzahlen des Fahrtenbuchs."""

    # Große, sich oft ändernde Attribute nur für Karte und Vorlagen – nicht für den Verlauf
    _unrecorded_attributes = frozenset({"version", "monat", "gesamt", "letzte_30_tage", "kalibrierung", "namen"})

    def __init__(
        self,
        kern: FahrtenbuchKern,
        entry: ConfigEntry,
        schluessel: str,
        entity_id: str,
        name: str | None,
        einheit: str | None,
        icon: str,
    ) -> None:
        super().__init__(kern, entry)
        self._schluessel = schluessel
        self.entity_id = entity_id
        self._attr_unique_id = f"{entry.entry_id}_{schluessel}"
        self._attr_name = name  # None = Name des Geräts („Fahrtenbuch“)
        self._attr_icon = icon
        if einheit:
            self._attr_native_unit_of_measurement = einheit
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> Any:
        return (self._kern.anzeige.get(self._schluessel) or {}).get("wert")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict((self._kern.anzeige.get(self._schluessel) or {}).get("attribute") or {})


class LadebelegeSensor(_Basis):
    """Zahl der Vorschläge aus Laderechnungen, Text für das Dashboard im Attribut md."""

    _attr_name = "Ladebelege zu prüfen"
    _attr_icon = "mdi:receipt-text-search-outline"
    _unrecorded_attributes = frozenset({"md"})

    def __init__(self, kern: FahrtenbuchKern, entry: ConfigEntry) -> None:
        super().__init__(kern, entry)
        self.entity_id = BELEGE_SENSOR
        self._attr_unique_id = f"{entry.entry_id}_ladebelege"

    @property
    def native_value(self) -> Any:
        return self._kern.belege.anzeige.get("wert") if self._kern.belege else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self._kern.belege.anzeige.get("attribute") or {}) if self._kern.belege else {}
