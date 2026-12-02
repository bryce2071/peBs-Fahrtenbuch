"""Attrappen der benötigten Home-Assistant-Schnittstellen für Tests ohne Home Assistant.

Nachgebildet ist nur, was die Integration nutzt – so lassen sich Ablauf, Fehlerfälle und Einrichtungsseiten
durchspielen. Ob die echte Home-Assistant-API genau so aussieht, prüfen diese Tests nicht.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import copy
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import Enum, StrEnum
import inspect
import os
import sys
import types
from typing import Any
from zoneinfo import ZoneInfo

ZEITZONE = ZoneInfo("Europe/Berlin")


class Uhr:
    """Von den Tests gesteuerte Uhr."""

    def __init__(self) -> None:
        self.jetzt = datetime(2026, 11, 23, 9, 0, tzinfo=ZEITZONE)

    def utcnow(self) -> datetime:
        return self.jetzt.astimezone(UTC)

    def now(self) -> datetime:
        return self.jetzt.astimezone(ZEITZONE)

    def stellen(self, wert: datetime) -> None:
        self.jetzt = wert

    def vor(self, **dauer: float) -> None:
        self.jetzt += timedelta(**dauer)


UHR = Uhr()


def _modul(name: str, **inhalt: Any) -> types.ModuleType:
    modul = sys.modules.get(name) or types.ModuleType(name)
    for schluessel, wert in inhalt.items():
        setattr(modul, schluessel, wert)
    sys.modules[name] = modul
    if "." in name:
        eltern, _, kurz = name.rpartition(".")
        setattr(_modul(eltern), kurz, modul)
    else:
        modul.__path__ = []  # type: ignore[attr-defined]
    return modul


# ---------------------------------------------------------------- voluptuous


class Invalid(Exception):
    pass


class Marker:
    def __init__(self, schema: str, default: Any = None, description: Any = None) -> None:
        self.schema = schema
        self.default = default
        self.description = description

    def __hash__(self) -> int:
        return hash(self.schema)

    def __eq__(self, anderes: object) -> bool:
        return str(anderes) == self.schema if not isinstance(anderes, Marker) else anderes.schema == self.schema

    def __str__(self) -> str:
        return self.schema


class Required(Marker):
    pass


class Optional(Marker):
    pass


class Schema:
    def __init__(self, schema: dict[Any, Any], extra: Any = None) -> None:
        self.schema = schema
        self.extra = extra

    def __call__(self, daten: Any) -> Any:
        return daten


# ---------------------------------------------------------------- aiohttp


class ClientError(Exception):
    pass


class ClientConnectorError(ClientError):
    pass


@dataclass
class ClientTimeout:
    total: float | None = None


class FormData:
    """Nachbau von aiohttp.FormData: merkt sich die Felder."""

    def __init__(self) -> None:
        self.felder: list[dict[str, Any]] = []

    def add_field(self, name: str, wert: Any, *, filename: str | None = None, content_type: str | None = None) -> None:
        self.felder.append({"name": name, "wert": wert, "filename": filename, "content_type": content_type})

    def feld(self, name: str) -> dict[str, Any] | None:
        return next((f for f in self.felder if f["name"] == name), None)


class WebAntwort:
    """Nachbau von aiohttp.web.Response / FileResponse."""

    def __init__(self, *, status: int = 200, text: str = "", body: Any = None, headers: Any = None, pfad: str = "") -> None:
        self.status = status
        self.text = text
        self.body = body
        self.headers = dict(headers or {})
        self.pfad = pfad


def FileResponse(pfad: str, *, headers: Any = None, status: int = 200) -> WebAntwort:  # noqa: N802
    return WebAntwort(status=status, headers=headers, pfad=str(pfad))


class HomeAssistantView:
    requires_auth = True
    url: str = ""
    name: str = ""

    def json(self, ergebnis: Any, status_code: int = 200, headers: Any = None) -> WebAntwort:
        import json  # noqa: PLC0415

        return WebAntwort(status=status_code, text=json.dumps(ergebnis, ensure_ascii=False), body=ergebnis, headers=headers)


class Antwort:
    def __init__(self, status: int, text: str | bytes, headers: dict[str, str] | None = None) -> None:
        self.status = status
        self._inhalt = text if isinstance(text, bytes) else str(text).encode("utf-8")
        self._text = text.decode("utf-8", "replace") if isinstance(text, bytes) else text
        self.headers = dict(headers or {"Content-Type": "application/json"})

    async def text(self, errors: str = "strict") -> str:
        return self._text

    async def read(self) -> bytes:
        return self._inhalt

    async def json(self, content_type: Any = None) -> Any:
        import json  # noqa: PLC0415

        return json.loads(self._text)

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise ClientError(f"HTTP {self.status}")

    async def __aenter__(self) -> Antwort:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None


class Sitzung:
    """Nachbau der aiohttp-Sitzung: merkt sich Aufrufe und liefert vorgegebene Antworten."""

    def __init__(self) -> None:
        self.aufrufe: list[dict[str, Any]] = []
        self.antworten: list[Any] = []

    def get(self, url: str, *, params: dict[str, Any], headers: dict[str, str], timeout: Any) -> Antwort:
        self.aufrufe.append({"url": url, "params": dict(params), "headers": dict(headers)})
        antwort = self.antworten.pop(0) if self.antworten else (200, "{}")
        if isinstance(antwort, Exception):
            raise antwort
        return Antwort(*antwort)

    def post(self, url: str, *, data: Any, headers: dict[str, str], timeout: Any) -> Antwort:
        self.aufrufe.append(
            {"url": url, "data": data.decode("utf-8") if isinstance(data, bytes) else data, "headers": dict(headers)}
        )
        antwort = (
            self.antworten.pop(0)
            if self.antworten
            else (200, '{"claude_code_session_id": "s1", "claude_code_session_url": "https://claude.ai/code/s1"}')
        )
        if isinstance(antwort, Exception):
            raise antwort
        return Antwort(*antwort)


SITZUNG = Sitzung()


# ---------------------------------------------------------------- core


def callback(funktion: Callable[..., Any]) -> Callable[..., Any]:
    return funktion


class SupportsResponse(StrEnum):
    NONE = "none"
    OPTIONAL = "optional"
    ONLY = "only"


class HomeAssistantError(Exception):
    pass


class ServiceValidationError(HomeAssistantError):
    pass


class ConfigEntryNotReady(HomeAssistantError):
    pass


@dataclass
class State:
    entity_id: str
    state: str
    attributes: dict[str, Any] = field(default_factory=dict)
    last_updated: datetime = field(default_factory=UHR.utcnow)


@dataclass
class Event:
    event_type: str
    data: dict[str, Any] = field(default_factory=dict)


class Zustaende:
    def __init__(self) -> None:
        self._werte: dict[str, State] = {}

    def get(self, entity_id: str) -> State | None:
        return self._werte.get(entity_id)

    def setzen(self, entity_id: str, wert: Any, attribute: dict[str, Any] | None = None) -> None:
        self._werte[entity_id] = State(entity_id, "unknown" if wert is None else str(wert), dict(attribute or {}))

    def async_all(self, domain: str | None = None) -> list[State]:
        return [s for eid, s in self._werte.items() if domain is None or eid.split(".")[0] == domain]

    def async_remove(self, entity_id: str) -> bool:
        return self._werte.pop(entity_id, None) is not None


@dataclass
class ServiceCall:
    domain: str
    service: str
    data: dict[str, Any]


class Dienste:
    def __init__(self, hass: FakeHass) -> None:
        self._hass = hass
        self.aufrufe: list[tuple[str, str, dict[str, Any]]] = []
        self.fehler: dict[tuple[str, str], Exception] = {}
        self.registriert: dict[tuple[str, str], tuple[Callable[..., Any], Any]] = {}
        self.vorhanden: set[tuple[str, str]] = {("notify", "mobile_app_handy"), ("notify", "mobile_app_tablet")}

    def has_service(self, domain: str, dienst: str) -> bool:
        return (domain, dienst) in self.vorhanden or (domain, dienst) in self.registriert

    def async_register(
        self, domain: str, dienst: str, handler: Callable[..., Any], schema: Any = None, supports_response: Any = None
    ) -> None:
        self.registriert[(domain, dienst)] = (handler, supports_response)

    async def async_call(
        self, domain: str, dienst: str, daten: dict[str, Any], blocking: bool = False, return_response: bool = False
    ) -> Any:
        await asyncio.sleep(0)
        if (domain, dienst) in self.registriert:
            handler, _ = self.registriert[(domain, dienst)]
            return await handler(ServiceCall(domain, dienst, dict(daten)))
        self.aufrufe.append((domain, dienst, copy.deepcopy(daten)))
        if (fehler := self.fehler.get((domain, dienst))) is not None:
            raise fehler
        if (domain, dienst) not in self.vorhanden:
            raise HomeAssistantError(f"Dienst {domain}.{dienst} fehlt")
        return None

    def gefiltert(self, domain: str, dienst: str | None = None) -> list[dict[str, Any]]:
        return [d for (dom, srv, d) in self.aufrufe if dom == domain and (dienst is None or srv == dienst)]


class Bus:
    def __init__(self) -> None:
        self.zuhoerer: dict[str, list[Callable[[Event], Any]]] = {}

    def async_listen(self, art: str, rueckruf: Callable[[Event], Any]) -> Callable[[], None]:
        self.zuhoerer.setdefault(art, []).append(rueckruf)
        return lambda: self.zuhoerer[art].remove(rueckruf)

    def async_fire(self, art: str, daten: dict[str, Any] | None = None) -> None:
        for rueckruf in list(self.zuhoerer.get(art, [])):
            rueckruf(Event(art, dict(daten or {})))


class Konfiguration:
    def __init__(self, ordner: str) -> None:
        self.config_dir = ordner

    def path(self, *teile: str) -> str:
        return os.path.join(self.config_dir, *teile)


class ConfigEntryState(Enum):
    LOADED = "loaded"
    NOT_LOADED = "not_loaded"
    SETUP_RETRY = "setup_retry"


class Eintraege:
    def __init__(self, hass: FakeHass) -> None:
        self._hass = hass
        self.liste: list[ConfigEntry] = []
        self.neu_geladen: list[str] = []

    def async_entries(self, domain: str) -> list[ConfigEntry]:
        return [e for e in self.liste if getattr(e, "domain", "fahrtenbuch") == domain]

    async def async_forward_entry_setups(self, entry: ConfigEntry, plattformen: list[Any]) -> None:
        hass = self._hass
        for plattform in plattformen:
            modul = __import__(f"custom_components.fahrtenbuch.{plattform}", fromlist=["x"])
            neue: list[Any] = []
            await modul.async_setup_entry(hass, entry, lambda entitaeten, neue=neue: neue.extend(entitaeten))
            for entitaet in neue:
                entitaet.hass = hass
                await entitaet.async_added_to_hass()
                entitaet.async_write_ha_state()
                hass.entitaeten[entitaet.entity_id] = entitaet

    async def async_unload_platforms(self, entry: ConfigEntry, plattformen: list[Any]) -> bool:
        for eid, entitaet in list(self._hass.entitaeten.items()):
            for rueckruf in getattr(entitaet, "_beim_entfernen", []):
                rueckruf()
            del self._hass.entitaeten[eid]
        return True

    async def async_reload(self, entry_id: str) -> None:
        self.neu_geladen.append(entry_id)


class Http:
    def __init__(self) -> None:
        self.pfade: list[Any] = []
        self.ansichten: list[Any] = []

    async def async_register_static_paths(self, pfade: list[Any]) -> None:
        self.pfade.extend(pfade)

    def register_view(self, ansicht: Any) -> None:
        self.ansichten.append(ansicht)


class FakeHass:
    def __init__(self, ordner: str) -> None:
        self.states = Zustaende()
        self.services = Dienste(self)
        self.config = Konfiguration(ordner)
        self.config_entries = Eintraege(self)
        self.http = Http()
        self.data: dict[str, Any] = {}
        self.zeitplan: list[tuple[int, int, Callable[..., Any]]] = []
        self.spaeter: list[tuple[float, Callable[..., Any]]] = []
        self.signale: dict[str, list[Callable[[], None]]] = {}
        self.entitaeten: dict[str, Any] = {}
        self.extra_js: list[str] = []
        self.aufgaben: list[asyncio.Task[Any]] = []
        self.bus = Bus()
        self.beobachter: dict[str, list[Callable[[Event], Any]]] = {}
        self.intervalle: list[tuple[Any, Callable[..., Any]]] = []
        self.gestartet = True

    def zustand_aendern(self, entity_id: str, wert: Any, attribute: dict[str, Any] | None = None) -> None:
        """Zustand setzen und die Beobachter (async_track_state_change_event) wie Home Assistant benachrichtigen."""
        alt = self.states.get(entity_id)
        self.states.setzen(entity_id, wert, attribute)
        neu = self.states.get(entity_id)
        for rueckruf in list(self.beobachter.get(entity_id, [])):
            rueckruf(Event("state_changed", {"entity_id": entity_id, "old_state": alt, "new_state": neu}))

    async def warten(self) -> None:
        """Offene Hintergrund-Aufgaben abwarten."""
        while True:
            offen = [a for a in self.aufgaben if not a.done()]
            if not offen:
                return
            await asyncio.gather(*offen, return_exceptions=True)

    async def async_add_executor_job(self, funktion: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.to_thread(funktion, *args)

    async def uhrzeit(self, stunde: int, minute: int) -> None:
        """Zeitplan auslösen, als wäre es jetzt stunde:minute."""
        UHR.stellen(UHR.now().replace(hour=stunde, minute=minute, second=0, microsecond=0))
        for h, m, aktion in list(self.zeitplan):
            if (h, m) == (stunde, minute):
                ergebnis = aktion(UHR.now())
                if inspect.iscoroutine(ergebnis):
                    await ergebnis

    async def spaeter_ausloesen(self) -> int:
        """Alle mit async_call_later geplanten Aufrufe ausführen (Uhr vorstellen). Gibt die Anzahl zurück."""
        anzahl = 0
        while self.spaeter:
            verzoegerung, aktion = self.spaeter.pop(0)
            UHR.vor(seconds=verzoegerung)
            ergebnis = aktion(UHR.now())
            if inspect.iscoroutine(ergebnis):
                await ergebnis
            anzahl += 1
        return anzahl


def async_track_time_change(
    hass: FakeHass, aktion: Callable[..., Any], hour: int, minute: int, second: int = 0
) -> Callable[[], None]:
    eintrag = (hour, minute, aktion)
    hass.zeitplan.append(eintrag)
    return lambda: hass.zeitplan.remove(eintrag)


def async_track_state_change_event(
    hass: FakeHass, entity_ids: list[str], rueckruf: Callable[[Event], Any]
) -> Callable[[], None]:
    for eid in entity_ids:
        hass.beobachter.setdefault(eid, []).append(rueckruf)

    def abmelden() -> None:
        for eid in entity_ids:
            if rueckruf in hass.beobachter.get(eid, []):
                hass.beobachter[eid].remove(rueckruf)

    return abmelden


def async_at_started(hass: FakeHass, rueckruf: Callable[[Any], Any]) -> Callable[[], None]:
    if hass.gestartet:
        rueckruf(hass)
    return lambda: None


def slugify(text: str) -> str:
    import re  # noqa: PLC0415

    ersetzt = text.lower().replace("ä", "a").replace("ö", "o").replace("ü", "u").replace("ß", "ss")
    return re.sub(r"[^a-z0-9]+", "_", ersetzt).strip("_")


# ---------------------------------------------------------------- Verlauf (recorder)


class Verlauf:
    """Vom Test vorgegebener Verlauf: {entity_id: [State, …]}."""

    def __init__(self) -> None:
        self.daten: dict[str, list[State]] = {}
        self.aufrufe: list[dict[str, Any]] = []

    def get_significant_states(
        self, hass: Any, start: datetime, ende: datetime, eids: list[str], filters: Any = None, **kwargs: Any
    ) -> dict[str, list[State]]:
        self.aufrufe.append({"start": start, "ende": ende, "eids": list(eids), **kwargs})
        return {eid: [s for s in self.daten.get(eid, []) if s.last_updated <= ende] for eid in eids}


VERLAUF = Verlauf()


class Recorder:
    async def async_add_executor_job(self, funktion: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.to_thread(funktion, *args)


def get_instance(hass: Any) -> Recorder:
    return Recorder()


@dataclass
class StoredState:
    state: State


class RestoreDaten:
    last_states: dict[str, StoredState] = {}


def restore_daten(hass: Any) -> RestoreDaten:
    return RestoreDaten()


def async_track_time_interval(hass: FakeHass, aktion: Callable[..., Any], intervall: Any) -> Callable[[], None]:
    eintrag = (intervall, aktion)
    hass.intervalle.append(eintrag)
    return lambda: hass.intervalle.remove(eintrag)


def async_call_later(hass: FakeHass, verzoegerung: float, aktion: Callable[..., Any]) -> Callable[[], None]:
    eintrag = (verzoegerung, aktion)
    hass.spaeter.append(eintrag)

    def abbrechen() -> None:
        if eintrag in hass.spaeter:
            hass.spaeter.remove(eintrag)

    return abbrechen


def async_dispatcher_send(hass: FakeHass, signal: str) -> None:
    for rueckruf in list(hass.signale.get(signal, [])):
        rueckruf()


def async_dispatcher_connect(hass: FakeHass, signal: str, rueckruf: Callable[[], None]) -> Callable[[], None]:
    hass.signale.setdefault(signal, []).append(rueckruf)
    return lambda: hass.signale[signal].remove(rueckruf)


def async_get_clientsession(hass: FakeHass, verify_ssl: bool = True) -> Sitzung:
    return SITZUNG


def add_extra_js_url(hass: FakeHass, url: str) -> None:
    hass.extra_js.append(url)


def remove_extra_js_url(hass: FakeHass, url: str) -> None:
    hass.extra_js.remove(url)


@dataclass
class StaticPathConfig:
    url_path: str
    path: str
    cache_headers: bool = True


class ConfigEntry:
    def __init__(self, hass: FakeHass, options: dict[str, Any], *, entry_id: str = "eintrag1") -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.title = "Fahrtenbuch"
        self.aufgaben: list[asyncio.Task[Any]] = []
        self.options = options
        self.data: dict[str, Any] = {}
        self.runtime_data: Any = None
        self.state = ConfigEntryState.NOT_LOADED
        self.beim_entladen: list[Callable[[], Any]] = []

    def __class_getitem__(cls, _: Any) -> type[ConfigEntry]:
        return cls

    def async_on_unload(self, funktion: Callable[[], Any]) -> None:
        self.beim_entladen.append(funktion)

    def add_update_listener(self, zuhoerer: Any) -> Callable[[], None]:
        return lambda: None

    def async_create_background_task(self, hass: Any, ziel: Any, name: str, eager_start: bool = True) -> Any:
        aufgabe = asyncio.get_running_loop().create_task(ziel, name=name)
        self.aufgaben.append(aufgabe)
        hass.aufgaben.append(aufgabe)
        return aufgabe

    async def entladen(self) -> None:
        from custom_components import fahrtenbuch  # noqa: PLC0415

        assert await fahrtenbuch.async_unload_entry(self.hass, self)
        for aufgabe in list(self.aufgaben):
            aufgabe.cancel()
        while self.beim_entladen:
            self.beim_entladen.pop()()
        self.state = ConfigEntryState.NOT_LOADED


class FlowHandler:
    hass: FakeHass

    def async_show_form(
        self,
        *,
        step_id: str,
        data_schema: Any = None,
        errors: dict[str, str] | None = None,
        description_placeholders: dict[str, str] | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        return {
            "type": "form",
            "step_id": step_id,
            "data_schema": data_schema,
            "errors": errors or {},
            "description_placeholders": description_placeholders,
        }

    def async_create_entry(
        self, *, data: Any, title: str | None = None, options: Any = None, **_: Any
    ) -> dict[str, Any]:
        return {"type": "create_entry", "title": title, "data": data, "options": options}


class ConfigFlow(FlowHandler):
    def __init_subclass__(cls, domain: str | None = None, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        cls.domain = domain

    async def async_set_unique_id(self, unique_id: str) -> None:
        self.unique_id = unique_id

    def _abort_if_unique_id_configured(self) -> None:
        return None


class OptionsFlow(FlowHandler):
    config_entry: ConfigEntry


# ---------------------------------------------------------------- Entitäten


class Entity:
    hass: Any = None
    entity_id: str | None = None
    _attr_has_entity_name = False
    _attr_should_poll = True
    _attr_unique_id: str | None = None
    _attr_device_info: Any = None
    _attr_name: str | None = None
    _attr_icon: str | None = None

    @property
    def unique_id(self) -> str | None:
        return self._attr_unique_id

    async def async_added_to_hass(self) -> None:
        pass

    def async_on_remove(self, funktion: Callable[[], None]) -> None:
        self.__dict__.setdefault("_beim_entfernen", []).append(funktion)

    def async_write_ha_state(self) -> None:
        if self.hass is None:
            raise RuntimeError("Entität ist nicht hinzugefügt")
        attribute = dict(self.extra_state_attributes or {})
        self.hass.states.setzen(self.entity_id, self.native_value, attribute)
        self.__dict__["schreibvorgaenge"] = self.__dict__.get("schreibvorgaenge", 0) + 1


class SensorEntity(Entity):
    native_value: Any = None
    extra_state_attributes: Any = None
    _attr_native_unit_of_measurement: str | None = None
    _attr_state_class: Any = None


class SensorStateClass(StrEnum):
    MEASUREMENT = "measurement"


class Platform(StrEnum):
    SENSOR = "sensor"


class DeviceEntryType(StrEnum):
    SERVICE = "service"


@dataclass(kw_only=True)
class DeviceInfo:
    identifiers: set[tuple[str, str]]
    name: str
    manufacturer: str | None = None
    model: str | None = None
    entry_type: DeviceEntryType | None = None
    sw_version: str | None = None


class Registry:
    def __init__(self, hass: FakeHass) -> None:
        self._hass = hass

    def async_get(self, entity_id: str) -> Any:
        return self._hass.entitaeten.get(entity_id)


class _Selektor:
    def __init__(self, konfig: Any = None) -> None:
        self.konfig = konfig or {}


class TextSelectorType(StrEnum):
    PASSWORD = "password"


class NumberSelectorMode(StrEnum):
    BOX = "box"


class SelectSelectorMode(StrEnum):
    DROPDOWN = "dropdown"


def SelectOptionDict(**werte: Any) -> dict[str, Any]:  # noqa: N802
    return dict(werte)


def _konfig(**werte: Any) -> dict[str, Any]:
    return dict(werte)


def installieren() -> None:
    """Attrappen als Module registrieren."""
    _modul(
        "voluptuous",
        Invalid=Invalid,
        Required=Required,
        Optional=Optional,
        Schema=Schema,
        Marker=Marker,
        ALLOW_EXTRA="allow_extra",
    )
    _modul(
        "aiohttp",
        ClientError=ClientError,
        ClientConnectorError=ClientConnectorError,
        ClientTimeout=ClientTimeout,
        FormData=FormData,
    )
    _modul(
        "aiohttp.web",
        Response=WebAntwort,
        StreamResponse=WebAntwort,
        FileResponse=FileResponse,
        Request=object,
    )
    _modul("homeassistant")
    _modul("homeassistant.const", Platform=Platform)
    _modul(
        "homeassistant.core",
        callback=callback,
        Event=Event,
        HomeAssistant=FakeHass,
        ServiceCall=ServiceCall,
        ServiceResponse=dict,
        SupportsResponse=SupportsResponse,
        State=State,
    )
    _modul(
        "homeassistant.exceptions",
        HomeAssistantError=HomeAssistantError,
        ServiceValidationError=ServiceValidationError,
        ConfigEntryNotReady=ConfigEntryNotReady,
    )
    _modul(
        "homeassistant.config_entries",
        ConfigEntry=ConfigEntry,
        ConfigEntryState=ConfigEntryState,
        ConfigFlow=ConfigFlow,
        ConfigFlowResult=dict,
        OptionsFlow=OptionsFlow,
    )
    _modul("homeassistant.components")
    _modul(
        "homeassistant.components.frontend", add_extra_js_url=add_extra_js_url, remove_extra_js_url=remove_extra_js_url
    )
    _modul("homeassistant.components.http", StaticPathConfig=StaticPathConfig, HomeAssistantView=HomeAssistantView)
    _modul("homeassistant.components.sensor", SensorEntity=SensorEntity, SensorStateClass=SensorStateClass)
    _modul("homeassistant.components.recorder", get_instance=get_instance, history=VERLAUF)
    _modul("homeassistant.helpers.start", async_at_started=async_at_started)
    _modul("homeassistant.helpers.restore_state", async_get=restore_daten)
    _modul("homeassistant.helpers")
    _modul(
        "homeassistant.helpers.config_validation",
        config_entry_only_config_schema=lambda domain: {"nur_eintraege": domain},
    )
    _modul("homeassistant.helpers.typing", ConfigType=dict)
    _modul("homeassistant.helpers.aiohttp_client", async_get_clientsession=async_get_clientsession)
    _modul(
        "homeassistant.helpers.dispatcher",
        async_dispatcher_send=async_dispatcher_send,
        async_dispatcher_connect=async_dispatcher_connect,
    )
    _modul(
        "homeassistant.helpers.event",
        async_call_later=async_call_later,
        async_track_time_interval=async_track_time_interval,
        async_track_time_change=async_track_time_change,
        async_track_state_change_event=async_track_state_change_event,
    )
    _modul("homeassistant.helpers.entity_registry", async_get=Registry)
    _modul("homeassistant.helpers.device_registry", DeviceInfo=DeviceInfo, DeviceEntryType=DeviceEntryType)
    _modul("homeassistant.helpers.entity_platform", AddEntitiesCallback=Callable)
    _modul(
        "homeassistant.helpers.selector",
        BooleanSelector=_Selektor,
        TextSelector=_Selektor,
        TextSelectorConfig=_konfig,
        TextSelectorType=TextSelectorType,
        EntitySelector=_Selektor,
        EntitySelectorConfig=_konfig,
        NumberSelector=_Selektor,
        NumberSelectorConfig=_konfig,
        NumberSelectorMode=NumberSelectorMode,
        SelectSelector=_Selektor,
        SelectSelectorConfig=_konfig,
        SelectSelectorMode=SelectSelectorMode,
        SelectOptionDict=SelectOptionDict,
    )
    _modul("homeassistant.util", slugify=slugify)
    _modul("homeassistant.util.dt", utcnow=UHR.utcnow, now=UHR.now)
