"""Kern des Fahrtenbuchs: Erkennung live und aus dem Verlauf, Speicher, Sensoren und Dienste.

Ablauf wie in der früheren Pyscript-Fassung (pyscript/fahrtenbuch.py), mit denselben Dateien:
- ``<config>/fahrtenbuch/fahrtenbuch.json`` (Einträge) und ``zustand.json`` (Erkennung). Beim ersten Speichern
  eines Tages entsteht ``sicherung-JJJJ-MM-TT.json`` (14 Tage). Eine nicht lesbare Datei wird als
  ``fahrtenbuch.json.defekt-…`` beiseitegelegt und die letzte Sicherung geladen.
- Erster Start (noch keine Datei): die letzten 10 Tage aus dem Verlauf übernehmen, sobald Home Assistant läuft.
- Neue Fahrzeugdaten (Zeitpunkt der letzten Abfrage ändert sich): 5 s warten, dann Datenstand bilden und die
  Erkennung einen Schritt weiterschalten. Wallbox angesteckt/abgesteckt: Ladung zuhause beginnen/beenden.
- Täglich 00:04 speichern (Sicherung des Tages) und die Sensoren neu berechnen.
- Adressen über OpenStreetMap nur, wenn in den Einstellungen eingeschaltet (höchstens 1 Anfrage pro Sekunde).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import datetime
from functools import partial
import json
import logging
import threading
import time
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_change
from homeassistant.helpers.start import async_at_started

from . import logik, speicher, tankbelege, verbund
from .const import (
    ADRESSEN_NACHHOLEN_MAX,
    AGENT,
    DATEI,
    ENERGIE_ROLLEN,
    GEO_ABSTAND_S,
    GEO_ZEITLIMIT_S,
    MG_PAUSE_S,
    NOMINATIM_URL,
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
    OPT_NAME_E,
    OPT_NAME_V,
    OPT_STROM_CT,
    OPT_STROM_ENTITAET,
    ORDNER,
    SICHERUNGEN,
    SIGNAL_AKTUALISIERT,
    STANDARD,
    VERLAUF_TAGE,
    VERLAUF_TAGE_MAX,
    VERSION,
    WB_ABGESTECKT_S,
    WB_GETRENNT,
    ZEIT_TAEGLICH,
    ZUSTAND_DATEI,
)

_LOGGER = logging.getLogger(__name__)

TEXT_STARTET = "Fahrtenbuch startet noch."
TEXT_IMPORT = "Das Fahrtenbuch übernimmt gerade die letzten 10 Tage aus dem Verlauf – bitte gleich noch einmal."
EIGENE_FELDER = ["von_name", "nach_name", "ort_name", "fahrer", "notiz", "kwh_eingetragen", "preis_kwh", "betrag"]


def _wahr(wert: Any) -> bool:
    """True für True, 1 und Texte wie „true“, „ja“, „on“ (wie ``_ja`` der Logik, auch für echte Wahrheitswerte)."""
    if isinstance(wert, bool):
        return wert
    return logik._ja(wert)


def _liste_aus_text(text: Any) -> list[str]:
    if isinstance(text, (list, tuple)):
        return [str(x).strip() for x in text if str(x).strip()]
    return [x.strip() for x in str(text or "").split(",") if x.strip()]


def antwort_fehler(text: str) -> dict[str, Any]:
    _LOGGER.warning("Fahrtenbuch: %s", text)
    return {"ok": False, "fehler": text}


class FahrtenbuchKern:
    """Hält das Fahrtenbuch im Speicher, erkennt Fahrten und Ladungen und bedient die Dienste."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.opt: dict[str, Any] = {**STANDARD, **dict(entry.data or {}), **dict(entry.options or {})}
        self.rollen: dict[str, str] = {}
        for rolle in logik.QUELLEN:
            eid = str(self.opt.get(rolle) or "").strip()
            if eid:
                self.rollen[rolle] = eid
        self.status: dict[str, Any] = {
            "bereit": False,
            "fehler": "",
            "start": "",
            "gespeichert": "",
            "geo_t": "",
            "import": False,
        }
        self._offen_merker: str | None = None
        self._seq = 0
        self._schreiben: dict[str, Any] = {"lock": threading.Lock(), "geschrieben": 0, "anzahl": SICHERUNGEN}
        self._seq_z = 0
        self._schreiben_z: dict[str, Any] = {"lock": threading.Lock(), "geschrieben": 0}
        self._sperre = asyncio.Lock()
        self._geo_sperre = asyncio.Lock()
        self._geo_letzt = 0.0
        self._abmelden: list[Callable[[], None]] = []
        self._mg_timer: Callable[[], None] | None = None
        self.anzeige: dict[str, dict[str, Any]] = {}
        self.belege: Any = None  # Ladebelege, wenn eingeschaltet (belege_ablauf.Ladebelege)
        self.tankbelege: Any = None  # Tankbelege (tankbelege_ablauf.Tankbelege)
        self.entscheidungen: Any = None  # offene Tankbelege und Tankzahlungen für den peBs Assistent (assistent.py)

    # ------------------------------------------------------------ Einstellungen

    @property
    def name_e(self) -> str:
        return str(self.opt.get(OPT_NAME_E) or "").strip() or STANDARD[OPT_NAME_E]

    @property
    def name_v(self) -> str:
        return str(self.opt.get(OPT_NAME_V) or "").strip() or STANDARD[OPT_NAME_V]

    @property
    def firma_name(self) -> str:
        return str(self.opt.get(OPT_FIRMA_NAME) or "").strip() or STANDARD[OPT_FIRMA_NAME]

    @property
    def fahrer_aa(self) -> str:
        return str(self.opt.get(OPT_FAHRER_AA) or "").strip()

    @property
    def namen(self) -> dict[str, str]:
        """Anzeigenamen für die Karte (E-Auto, Verbrenner, Ort mit kostenlosem Laden)."""
        return {"e": self.name_e, "v": self.name_v, "firma": self.firma_name if logik.FIRMA_ZONE else ""}

    @property
    def belege_an(self) -> bool:
        return _wahr(self.opt.get(OPT_BELEGE))

    def _pfad(self, name: str) -> str:
        return self.hass.config.path(ORDNER, name)

    def _ordner(self) -> str:
        return self.hass.config.path(ORDNER)

    # ------------------------------------------------------------ Werte aus Home Assistant

    def _wert(self, eid: str, standard: Any = None) -> Any:
        if not eid:
            return standard
        st = self.hass.states.get(eid)
        if st is None or str(st.state) in logik.UNGUELTIG:
            return standard
        return st.state

    def _quelle(self, eid: str) -> str:
        """Woher ein Wert kommt (für die Einstellungen der Karte)."""
        if eid:
            st = self.hass.states.get(eid)
            if st is not None and str(st.state) not in logik.UNGUELTIG:
                return str(st.attributes.get("friendly_name") or eid)
        return "fest eingestellt"

    def _strompreis(self) -> float:
        """Netzstrompreis in €/kWh (Entität oder fester Wert in ct/kWh)."""
        fest = logik._zahl(self.opt.get(OPT_STROM_CT), 30.0)
        return logik._zahl(self._wert(self.opt.get(OPT_STROM_ENTITAET) or ""), fest) / 100.0

    def _benzinpreis(self) -> float:
        fest = logik._zahl(self.opt.get(OPT_BENZIN_EUR), 1.80)
        return logik._zahl(self._wert(self.opt.get(OPT_BENZIN_ENTITAET) or ""), fest)

    def _annahme_l100(self) -> float | None:
        """Angenommener Verbrauch des Verbrenners (l/100 km), bis zwei Volltankungen eingetragen sind."""
        fest = logik._zahl(self.opt.get(OPT_ANNAHME_L100), 0.0)
        wert = logik._zahl(self._wert(self.opt.get(OPT_ANNAHME_ENTITAET) or ""), fest)
        return round(wert, 2) if wert and wert > 0 else None

    def _normiert(self, rolle: str, zustand: Any, attribute: Any) -> Any:
        """Energie in Wh oder MWh in kWh umrechnen, Zustand der Wallbox vereinheitlichen; sonst unverändert."""
        if rolle == logik.WP_AUTO:
            return self._wb_wert(zustand)
        if rolle not in ENERGIE_ROLLEN or zustand is None:
            return zustand
        einheit = str((attribute or {}).get("unit_of_measurement") or "")
        faktor = {"Wh": 0.001, "MWh": 1000.0}.get(einheit)
        if faktor is None:
            return zustand
        try:
            return float(zustand) * faktor
        except (TypeError, ValueError):
            return zustand

    def _wb_wert(self, zustand: Any) -> Any:
        """Zustand „Auto angeschlossen“ der Wallbox: charging/ready/complete = angesteckt, „no car“ = abgesteckt.
        Ein Binärsensor (an = angesteckt) und übliche Texte für „getrennt“ werden darauf abgebildet."""
        if zustand is None or str(zustand) in logik.UNGUELTIG:
            return zustand
        if self.rollen.get(logik.WP_AUTO, "").startswith("binary_sensor."):
            return "ready" if str(zustand) == "on" else "no car"
        return "no car" if str(zustand).strip().lower() in WB_GETRENNT else zustand

    def _werte_jetzt(self) -> dict[str, list[Any]]:
        v: dict[str, list[Any]] = {}
        for rolle in logik.QUELLEN:
            eid = self.rollen.get(rolle)
            st = self.hass.states.get(eid) if eid else None
            if st is None:
                v[rolle] = [None, {}]
                continue
            attrs = dict(st.attributes)
            v[rolle] = [self._normiert(rolle, st.state, attrs), attrs if rolle == logik.TRACKER else {}]
        return v

    def _zonen_liste(self) -> list[dict[str, Any]]:
        """Alle Zonen (auch nachträglich angelegte), kleinste zuerst."""
        aus = []
        for st in self.hass.states.async_all("zone"):
            a = st.attributes
            lat = logik._zahl(a.get("latitude"), None)
            lon = logik._zahl(a.get("longitude"), None)
            if lat is None or lon is None:
                continue
            eid = st.entity_id
            n = a.get("friendly_name")
            name = logik.ZONEN_NAMEN.get(eid) or (str(n) if n else eid.replace("zone.", "").replace("_", " "))
            aus.append({"id": eid, "name": name, "lat": lat, "lon": lon, "radius": logik._zahl(a.get("radius"), 100.0)})
        return sorted(aus, key=lambda x: x["radius"])

    def _ctx(self) -> dict[str, Any]:
        """Werte aus Home Assistant, die die Logik braucht."""
        st = self.hass.states.get("zone.home")
        a = st.attributes if st is not None else {}
        return {
            "heim": [logik._zahl(a.get("latitude"), None), logik._zahl(a.get("longitude"), None)],
            "strompreis": self._strompreis(),
            "benzinpreis": self._benzinpreis(),
            "zl": self._zonen_liste(),
            "annahme": self._annahme_l100(),  # für „Fehlt ein Tankbeleg?“
        }

    # ------------------------------------------------------------ Start und Ende

    async def async_start(self) -> None:
        """Daten laden, Erkennung und Zeitplan anmelden."""
        logik.konfigurieren(
            heim_zonen=_liste_aus_text(self.opt.get(OPT_HEIM)),
            firma_zone=str(self.opt.get(OPT_FIRMA_ZONE) or "").strip(),
            firma_name=self.firma_name,
            aus=_liste_aus_text(self.opt.get(OPT_AUS)) or None,
        )
        neu = await self._laden()
        stunde, minute = ZEIT_TAEGLICH
        self._abmelden.append(async_track_time_change(self.hass, self._taeglich, hour=stunde, minute=minute, second=0))
        if upd := self.rollen.get(logik.UPD):
            self._abmelden.append(async_track_state_change_event(self.hass, [upd], self._upd_geaendert))
        if wb := self.rollen.get(logik.WP_AUTO):
            self._abmelden.append(async_track_state_change_event(self.hass, [wb], self._wb_geaendert))
        zaehler = [e for e in (self.rollen.get(logik.WP_SITZUNG), self.rollen.get(logik.WP_ZAEHLER)) if e]
        if zaehler:
            self._abmelden.append(async_track_state_change_event(self.hass, zaehler, self._zaehler_geaendert))
        if annahme := str(self.opt.get(OPT_ANNAHME_ENTITAET) or "").strip():
            self._abmelden.append(async_track_state_change_event(self.hass, [annahme], self._annahme_geaendert))
        if neu:
            self._abmelden.append(async_at_started(self.hass, self._erstimport_planen))
        else:
            self._abmelden.append(async_at_started(self.hass, self._start_pruefen))

    @callback
    def async_stop(self) -> None:
        while self._abmelden:
            self._abmelden.pop()()
        if self._mg_timer is not None:
            self._mg_timer()
            self._mg_timer = None

    async def _laden(self) -> bool:
        """Dateien lesen. True = es gab noch kein Fahrtenbuch (erster Start, Verlauf übernehmen)."""
        self.status["bereit"] = False
        pfad = self._pfad(DATEI)
        ergebnis = await self.hass.async_add_executor_job(speicher.datei_lesen, pfad)
        zustand = await self.hass.async_add_executor_job(speicher.datei_lesen, self._pfad(ZUSTAND_DATEI))
        db = ergebnis.get("daten")
        if ergebnis.get("defekt"):
            _LOGGER.error(
                "Fahrtenbuch: Datei nicht lesbar (%s) – lege sie beiseite und lade die letzte Sicherung",
                ergebnis["defekt"],
            )
            await self.hass.async_add_executor_job(
                speicher.defekt_beiseite, pfad, logik._jetzt().strftime("%Y%m%d-%H%M%S")
            )
            sicherung = await self.hass.async_add_executor_job(speicher.letzte_sicherung, self._ordner())
            db = sicherung.get("daten")
            if db is not None:
                _LOGGER.warning("Fahrtenbuch: Sicherung %s geladen", sicherung.get("datei", ""))
        if zustand.get("defekt"):
            _LOGGER.warning("Fahrtenbuch: Erkennungszustand nicht lesbar (%s) – beginne neu", zustand["defekt"])
        logik._DB.clear()
        logik._Z.clear()
        self.status["start"] = logik._iso(logik._jetzt())
        if db is None:
            # Leere Datei sofort anlegen: Startet Home Assistant während des Imports neu, wird er nicht
            # wiederholt (nachholen geht mit dem Dienst „Einträge neu aufbauen“).
            logik._DB.update(logik._neue_db())
            logik._Z.update(logik._leerer_zustand())
            await self._daten_speichern()
            await self._zustand_speichern()
            self.status["import"] = True
            self._sensoren(senden=False)
            return True
        logik._DB.update(db)
        for k in ["fahrten", "ladungen", "tankungen", "orte"]:
            logik._DB.setdefault(k, [])
        logik._DB.setdefault("zonenpreise", dict(logik.ZONENPREISE_START))
        logik._DB.setdefault("geo", {})
        logik._DB.setdefault("einstellungen", dict(logik.EINSTELLUNGEN_START))
        logik._Z.update(zustand.get("daten") or logik._leerer_zustand())
        if ergebnis.get("defekt"):
            await self._daten_speichern()
        self.status["bereit"] = True
        self.status["fehler"] = ""
        self._sensoren(senden=False)
        return False

    def _zuletzt_verarbeitet(self) -> str | None:
        """Zeitpunkt des zuletzt verarbeiteten Datenstands (Ruhe, laufende Fahrt, Laden unterwegs)."""
        z = logik._Z
        zuletzt = None
        for t in (
            (z.get("ruhe") or {}).get("t"),
            (z.get("fahrt") or {}).get("prev_t"),
            (z.get("laden_u") or {}).get("t1"),
        ):
            if logik._dt(t) is not None:
                zuletzt = logik._spaeter(zuletzt, t)
        return zuletzt

    @callback
    def _start_pruefen(self, _hass: HomeAssistant | None = None) -> None:
        """Nach dem Start: was während des Neustarts kam, gleich verarbeiten – neuere Fahrzeugdaten (sonst
        bliebe z. B. eine Fahrt bis zur nächsten Abfrage offen) und eine inzwischen abgesteckte Wallbox."""
        if not self.status["bereit"]:
            return
        lh = logik._Z.get("laden_h")
        if lh is not None and self._wb_wert(self._wert(self.rollen.get(logik.WP_AUTO, ""))) == "no car":
            self.entry.async_create_background_task(self.hass, self._wb_verarbeiten("no car"), "fahrtenbuch_wallbox")
        s = logik._baue_datenstand(self._werte_jetzt())
        if s is None:
            return
        zuletzt = self._zuletzt_verarbeitet()
        if zuletzt is None or logik._dt(s["t"]) > logik._dt(zuletzt):
            if self._mg_timer is not None:
                self._mg_timer()
            self._mg_timer = async_call_later(self.hass, MG_PAUSE_S, self._mg_faellig)

    @callback
    def _erstimport_planen(self, _hass: HomeAssistant | None = None) -> None:
        self.entry.async_create_background_task(self.hass, self._erstimport(), "fahrtenbuch_erstimport")

    async def _erstimport(self) -> None:
        """Beim allerersten Start: letzte 10 Tage aus dem Verlauf übernehmen."""
        self.status["import"] = True
        try:
            async with self._sperre:
                erg = await self._nachtragen(VERLAUF_TAGE, True)
            _LOGGER.info("Fahrtenbuch: erster Start, aus dem Verlauf übernommen: %s", erg)
        except Exception as err:  # noqa: BLE001 – wie in der Pyscript-Fassung: ohne Verlauf weiter
            _LOGGER.error("Fahrtenbuch: Verlauf nicht übernommen: %s", err)
        logik._DB["import_fertig"] = logik._iso(logik._jetzt())
        await self._daten_speichern()
        await self._zustand_speichern()
        self.status["import"] = False
        self.status["bereit"] = True
        self._sensoren()

    # ------------------------------------------------------------ Speichern

    async def _daten_speichern(self) -> None:
        self._seq += 1
        text = json.dumps(logik._DB, ensure_ascii=False, separators=(",", ":"))
        sicherung = "sicherung-" + logik._jetzt().strftime("%Y-%m-%d") + ".json"
        await self.hass.async_add_executor_job(
            speicher.daten_schreiben, self._pfad(DATEI), text, sicherung, self._seq, self._schreiben
        )
        self.status["gespeichert"] = logik._iso(logik._jetzt())

    async def _zustand_speichern(self) -> None:
        self._seq_z += 1
        text = json.dumps(logik._Z, ensure_ascii=False, separators=(",", ":"))
        await self.hass.async_add_executor_job(
            speicher.daten_schreiben, self._pfad(ZUSTAND_DATEI), text, "", self._seq_z, self._schreiben_z
        )

    async def _nach_aenderung(self, daten: bool = True) -> None:
        if daten:
            logik._DB["aenderung"] = int(logik._DB.get("aenderung", 0)) + 1
            await self._daten_speichern()
        self._sensoren()

    async def _taeglich(self, _jetzt: datetime.datetime | None = None) -> None:
        if self.status["bereit"]:
            await self._daten_speichern()
            self._sensoren()

    # ------------------------------------------------------------ Sensoren

    @callback
    def _sensoren(self, a: dict[str, Any] | None = None, senden: bool = True) -> None:
        ctx = self._ctx()
        if a is None:
            a = logik._auswerten_n(ctx)
        jetzt = logik._jetzt()
        monat = logik._summe(a, jetzt.strftime("%Y-%m"))
        gesamt = logik._summe(a)
        d30 = logik._summe(a, None, jetzt - datetime.timedelta(days=30))
        mg_v = d30["mg"]["verbrauch_steckdose"]
        if mg_v is None:
            mg_v = gesamt["mg"]["verbrauch_steckdose"]
        mg_e = d30["mg"]["eur_100"]
        if mg_e is None:
            mg_e = gesamt["mg"]["eur_100"]
        as_v = gesamt["astra"]["l100"]
        as_e = gesamt["astra"]["eur100"]
        teile = []
        mg_akku = d30["mg"]["verbrauch_akku"]
        if mg_v is not None:
            teile.append(self.name_e + " " + f"{mg_v:.1f}".replace(".", ",") + " kWh/100 km")
        elif mg_akku is not None:
            teile.append(self.name_e + " " + f"{mg_akku:.1f}".replace(".", ",") + " kWh/100 km (Akku)")
        if as_v is not None:
            teile.append(self.name_v + " " + f"{as_v:.1f}".replace(".", ",") + " l/100 km")
        letzte = a["fahrten"][-1] if a["fahrten"] else None
        self.anzeige = {
            "haupt": {
                "wert": (" · ".join(teile) if teile else "keine Daten")[:250],
                "attribute": {
                    "version": int(logik._DB.get("aenderung", 0)),
                    "monat": monat,
                    "gesamt": gesamt,
                    "letzte_30_tage": d30,
                    "offen": logik._offen_text(ctx),
                    "fahrten": len(a["fahrten"]),
                    "ladungen": len(a["ladungen"]),
                    "tankungen": len(a["tankungen"]),
                    "kalibrierung": a["kal"],
                    "letzte_fahrt": (
                        letzte["von_text"] + " → " + letzte["nach_text"] + " (" + str(letzte["km"]) + " km)"
                    )
                    if letzte
                    else "",
                    "stand": jetzt.strftime("%d.%m. %H:%M"),
                    "namen": self.namen,
                    "annahme_l100": self._annahme_l100(),
                    "tankbelege_neu": self.tankbelege.anzahl_neu() if self.tankbelege is not None else 0,
                },
            },
            "e_verbrauch": {
                "wert": mg_v,
                "attribute": {
                    "akku_30_tage": d30["mg"]["verbrauch_akku"],
                    "gesamt": gesamt["mg"]["verbrauch_steckdose"],
                },
            },
            "e_kosten": {"wert": mg_e, "attribute": {}},
            "v_verbrauch": {"wert": as_v, "attribute": {}},
            "v_kosten": {"wert": as_e, "attribute": {}},
        }
        if senden:
            async_dispatcher_send(self.hass, SIGNAL_AKTUALISIERT)

    # ------------------------------------------------------------ Erkennung live

    @callback
    def _upd_geaendert(self, event: Event) -> None:
        neu = event.data.get("new_state")
        alt = event.data.get("old_state")
        if not self.status["bereit"] or neu is None or str(neu.state) in logik.UNGUELTIG:
            return
        if alt is not None and alt.state == neu.state:
            return
        if self._mg_timer is not None:
            self._mg_timer()
        self._mg_timer = async_call_later(self.hass, MG_PAUSE_S, self._mg_faellig)

    async def _mg_faellig(self, _jetzt: datetime.datetime | None = None) -> None:
        self._mg_timer = None
        async with self._sperre:
            try:
                s = logik._baue_datenstand(self._werte_jetzt())
                if s is None:
                    return
                neu = logik._schritt(logik._Z, s)
                await self._verarbeiten(neu)
                await self._zustand_speichern()
                if neu:
                    await self._daten_speichern()
                offen = logik._offen_text(self._ctx())
                if neu or offen != self._offen_merker:
                    self._offen_merker = offen
                    self._sensoren()
            except Exception:  # noqa: BLE001 – die Erkennung soll beim nächsten Datenstand weiterlaufen
                _LOGGER.exception("Fahrtenbuch: Datenstand nicht verarbeitet")

    @callback
    def _wb_geaendert(self, event: Event) -> None:
        neu = event.data.get("new_state")
        alt = event.data.get("old_state")
        if not self.status["bereit"] or neu is None or str(neu.state) in logik.UNGUELTIG:
            return
        wert = str(self._wb_wert(neu.state))
        if alt is not None and str(self._wb_wert(alt.state)) == wert:
            return
        self.entry.async_create_background_task(self.hass, self._wb_verarbeiten(wert), "fahrtenbuch_wallbox")

    async def _wb_verarbeiten(self, wert: str) -> None:
        if wert == "no car":
            # abgesteckt: die letzten Zählerstände abwarten
            await asyncio.sleep(WB_ABGESTECKT_S)
        async with self._sperre:
            try:
                neu = logik._wallbox(
                    logik._Z, wert, logik._iso(logik._jetzt()), logik._wb_messung(self._werte_jetzt(), self._ctx())
                )
                await self._verarbeiten(neu)
                await self._zustand_speichern()
                if neu:
                    await self._daten_speichern()
                self._sensoren()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Fahrtenbuch: Wallbox nicht verarbeitet")

    @callback
    def _zaehler_geaendert(self, event: Event) -> None:
        neu = event.data.get("new_state")
        alt = event.data.get("old_state")
        if not self.status["bereit"] or neu is None:
            return
        if alt is not None and alt.state == neu.state:
            return
        lh = logik._Z.get("laden_h")
        if lh is None:
            return
        m = logik._wb_messung(self._werte_jetzt(), self._ctx())
        if m.get("sitzung") is not None:
            lh["s_max"] = max(lh.get("s_max") or 0.0, m["sitzung"])
        if lh.get("z0") is None and m.get("zaehler") is not None:
            lh["z0"] = m["zaehler"]

    @callback
    def _annahme_geaendert(self, event: Event) -> None:
        if self.status["bereit"]:
            self._sensoren()

    async def _verarbeiten(self, neu: list[Any]) -> None:
        for e in neu:
            i = await self._eintragen(e[0], e[1], True)
            if i is not None:
                _LOGGER.info("Fahrtenbuch: neu %s %s", e[0], i)

    async def _eintragen(self, art: str, roh: dict[str, Any], mit_geo: bool = True) -> str | None:
        e = dict(roh)
        if art == "fahrt":
            if logik._ist_doppelt("fahrt", e):
                return None
            e["id"] = logik._neue_id("f", e["t0"], logik._DB["fahrten"])
            if e.get("aa") and self.fahrer_aa:
                e["fahrer"] = self.fahrer_aa
            e.pop("aa", None)
            logik._DB["fahrten"].append(e)
            if mit_geo:
                await self._geo_falls_noetig(e.get("von"))
                await self._geo_falls_noetig(e.get("nach"))
        else:
            if logik._ist_doppelt("laden", e):
                return None
            e["id"] = logik._neue_id("l", e["t0"], logik._DB["ladungen"])
            logik._DB["ladungen"].append(e)
            if mit_geo:
                await self._geo_falls_noetig(e.get("ort"))
        logik._DB["aenderung"] = int(logik._DB.get("aenderung", 0)) + 1
        return e["id"]

    # ------------------------------------------------------------ Verlauf

    async def _verlauf_holen(self, start: datetime.datetime, ende: datetime.datetime) -> dict[str, list[Any]]:
        """Verlauf aller Quellen: {rolle: [[zeit_iso, zustand, attribute], …]} (Attribute nur beim Standort)."""
        from homeassistant.components.recorder import get_instance, history  # noqa: PLC0415

        eids = sorted(set(self.rollen.values()))
        utc = datetime.timezone.utc
        roh = await get_instance(self.hass).async_add_executor_job(
            partial(
                history.get_significant_states,
                self.hass,
                start.astimezone(utc),
                ende.astimezone(utc),
                eids,
                None,
                include_start_time_state=True,
                significant_changes_only=False,
                minimal_response=False,
                no_attributes=False,
            )
        )
        aus: dict[str, list[Any]] = {}
        for rolle, eid in self.rollen.items():
            lst = []
            for s in roh.get(eid, []):
                if isinstance(s, dict):
                    t = s.get("last_updated") or s.get("last_changed")
                    z = s.get("state")
                    a = s.get("attributes") or {}
                else:
                    t = s.last_updated.isoformat()
                    z = s.state
                    a = s.attributes
                att = None
                if rolle == logik.TRACKER:
                    att = {"lat": a.get("latitude"), "lon": a.get("longitude"), "zonen": list(a.get("in_zones") or [])}
                lst.append([str(t), self._normiert(rolle, z, a), att])
            aus[rolle] = lst
        return aus

    async def _nachtragen(self, tage: int, zustand_uebernehmen: bool) -> dict[str, int]:
        jetzt = logik._jetzt()
        v = await self._verlauf_holen(jetzt - datetime.timedelta(days=tage), jetzt)
        neu, z = await self.hass.async_add_executor_job(logik._nachspielen, v, self._ctx())
        zahl = {"fahrt": 0, "laden": 0}
        for e in neu:
            if await self._eintragen(e[0], e[1], False) is not None:
                zahl[e[0]] = zahl[e[0]] + 1
        if zustand_uebernehmen:
            logik._Z.clear()
            logik._Z.update(z)
        return {"fahrten": zahl["fahrt"], "ladungen": zahl["laden"], "erkannt": len(neu)}

    # ------------------------------------------------------------ Adressen (OpenStreetMap)

    async def _geo(self, lat: Any, lon: Any) -> str | None:
        """Adresse über OpenStreetMap (Nominatim), höchstens 1 Anfrage pro Sekunde, mit Zwischenspeicher."""
        key = logik._geo_key(lat, lon)
        g = logik._DB.setdefault("geo", {})
        if key in g:
            return g[key]
        async with self._geo_sperre:
            if key in g:
                return g[key]
            warten = GEO_ABSTAND_S - (time.monotonic() - self._geo_letzt)
            if self._geo_letzt and warten > 0:
                await asyncio.sleep(warten)
            self.status["geo_t"] = logik._iso(logik._jetzt())
            params = {
                "format": "jsonv2",
                "zoom": "18",
                "addressdetails": "1",
                "lat": f"{float(lat):.5f}",
                "lon": f"{float(lon):.5f}",
            }
            try:
                sitzung = async_get_clientsession(self.hass)
                async with sitzung.get(
                    NOMINATIM_URL,
                    params=params,
                    headers={"User-Agent": AGENT, "Accept-Language": "de"},
                    timeout=aiohttp.ClientTimeout(total=GEO_ZEITLIMIT_S),
                ) as antwort:
                    antwort.raise_for_status()
                    d = await antwort.json(content_type=None)
            except (aiohttp.ClientError, TimeoutError, ValueError) as err:
                _LOGGER.warning("Fahrtenbuch: Adresse nicht gefunden: %s", err)
                return None
            finally:
                self._geo_letzt = time.monotonic()
        if not isinstance(d, dict):
            return None
        a = d.get("address") or {}
        strasse = a.get("road") or a.get("pedestrian") or a.get("footway") or a.get("path") or a.get("square") or ""
        nr = a.get("house_number") or ""
        ort = a.get("village") or a.get("town") or a.get("city") or a.get("municipality") or a.get("suburb") or ""
        teile = [x for x in [(strasse + (" " + nr if nr else "")).strip(), ort] if x]
        name = ", ".join(teile) if teile else str(d.get("display_name") or "")[:60]
        if name:
            g[key] = name
        return name or None

    async def _geo_falls_noetig(self, o: dict[str, Any] | None) -> None:
        if not (logik._DB.get("einstellungen") or {}).get("adressen_osm"):
            return
        if not o or o.get("lat") is None or o.get("lon") is None:
            return
        c = self._ctx()
        if logik._ort_text(o, None, c["zl"], c["heim"])[1] != "":
            return
        await self._geo(o["lat"], o["lon"])

    async def _adressen_nachholen(self) -> None:
        """Fehlende Adressen für bisherige Einträge nachschlagen (höchstens 60 auf einmal)."""
        c = self._ctx()
        zl = c["zl"]
        orte = []
        for f in logik._DB["fahrten"]:
            orte.append(f.get("von"))
            orte.append(f.get("nach"))
        for lad in logik._DB["ladungen"]:
            orte.append(lad.get("ort"))
        n = 0
        for o in orte:
            if n >= ADRESSEN_NACHHOLEN_MAX:
                break
            if not o or o.get("lat") is None:
                continue
            if logik._ort_text(o, None, zl, c["heim"])[1] != "":
                continue
            if logik._geo_key(o["lat"], o["lon"]) in (logik._DB.get("geo") or {}):
                continue
            await self._geo(o["lat"], o["lon"])
            n = n + 1
        if n:
            await self._nach_aenderung()

    # ------------------------------------------------------------ Dienste

    async def async_dienst(self, name: str, daten: dict[str, Any]) -> dict[str, Any]:
        if name == "status":
            return self._status()
        if name == "verbund_suchen":  # peBs-Verbund (ab 1.15.0), nur lesen
            belege = getattr(self.tankbelege, "belege", None) or {}
            bank = getattr(self.entscheidungen, "_bank", None) or {}  # zuletzt geholte Tankzahlungen, nichts neu
            return {"ok": True, "name": verbund.NAME, "karte": verbund.KARTE,
                    "treffer": verbund.suchen(list(logik._DB.get("tankungen") or []), dict(belege),
                                              daten.get("bezuege"), list(bank.get("buchungen") or []))}
        if name == "verbund_korrektur":  # ab 1.16.0: im peBs Assistenten zurücknehmen
            if self.tankbelege is None:
                return antwort_fehler(TEXT_STARTET)
            return await self.tankbelege.korrektur(daten)
        if name.startswith("ladebelege_"):
            if self.belege is None:
                return antwort_fehler(
                    "Ladebelege sind ausgeschaltet (Einstellungen der Integration Fahrtenbuch → Laderechnungen)."
                )
            return await self.belege.async_dienst(name, daten)
        if name.startswith("tankbelege_"):
            if self.tankbelege is None:
                return antwort_fehler(TEXT_STARTET)
            return await self.tankbelege.async_dienst(name, daten)
        if name.startswith("assistent_"):
            if self.entscheidungen is None:
                return antwort_fehler(TEXT_STARTET)
            return await self.entscheidungen.async_dienst(name, daten)
        if not self.status["bereit"]:
            if name == "liste":
                if self.status.get("import"):
                    return antwort_fehler(TEXT_IMPORT)
                return antwort_fehler(
                    "Fahrtenbuch startet noch – bitte gleich noch einmal. " + self.status.get("fehler", "")
                )
            return antwort_fehler(TEXT_STARTET)
        aktion = {
            "liste": self._liste,
            "tanken": self._tanken,
            "aendern": self.aendern,
            "ort_benennen": self._ort_benennen,
            "loeschen": self._loeschen,
            "einstellungen": self._einstellungen,
            "nachtragen": self._nachtragen_dienst,
            "neu_aufbauen": self._neu_aufbauen,
        }.get(name)
        if aktion is None:
            return antwort_fehler("Unbekannter Dienst: " + name)
        return await aktion(daten)

    def _status(self) -> dict[str, Any]:
        return {
            "status": dict(self.status),
            "zustand": json.loads(json.dumps(logik._Z, default=str)),
            "anzahl": {
                "fahrten": len(logik._DB.get("fahrten") or []),
                "ladungen": len(logik._DB.get("ladungen") or []),
                "tankungen": len(logik._DB.get("tankungen") or []),
            },
            "kalibrierung": logik._kalibrierung() if self.status["bereit"] else None,
            "version": VERSION,
            "quellen": dict(self.rollen),
        }

    async def _liste(self, d: dict[str, Any]) -> dict[str, Any]:
        c = self._ctx()
        alle = d.get("alle_ladungen") in [True, 1, "1", "true", "True", "on"]
        aus = logik._liste_n(logik._auswerten_n(c), str(d.get("monat") or "").strip()[:7], c, alle)
        aus["einstellungen"] = dict(
            aus["einstellungen"],
            strompreis_quelle=self._quelle(str(self.opt.get(OPT_STROM_ENTITAET) or "")),
            benzinpreis_quelle=self._quelle(str(self.opt.get(OPT_BENZIN_ENTITAET) or "")),
            annahme_quelle=self._quelle(str(self.opt.get(OPT_ANNAHME_ENTITAET) or "")),
        )
        aus["namen"] = self.namen
        aus["annahme_l100"] = self._annahme_l100()
        aus["ladebelege"] = self.belege is not None
        tb = self.tankbelege
        aus["tankbelege"] = {
            "paperless": tb is not None and tb.paperless() is not None,
            "vorschlaege": tb.vorschlaege() if tb is not None else [],
        }
        return aus

    async def _tanken(self, d: dict[str, Any]) -> dict[str, Any]:
        tid = str(d.get("id") or "")
        # Beleg: fehlt das Feld, bleibt er, wie er ist; "" nimmt ihn ab
        beleg = None if d.get("beleg") is None else str(d.get("beleg")).strip()
        bekannt = self.tankbelege.belege if self.tankbelege is not None else {}
        if beleg and (not tankbelege.ID_RE.match(beleg) or beleg not in bekannt):
            return antwort_fehler("Den Beleg gibt es nicht (mehr) – bitte noch einmal wählen.")
        try:
            k = int(round(logik._zahl(d.get("km"), 0)))
            liter = logik._zahl(d.get("liter"), 0)
            p = logik._zahl(d.get("preis_l"), 0)
            b = logik._zahl(d.get("betrag"), 0)
            if k <= 0:
                return antwort_fehler("Bitte den km-Stand angeben.")
            if liter <= 0:
                return antwort_fehler("Bitte die getankten Liter angeben.")
            quelle = "eingetragen"
            if p <= 0 and b > 0:
                p = b / liter
            elif p > 0 and b <= 0:
                b = p * liter
            elif p <= 0 and b <= 0:
                p = self._benzinpreis()
                b = p * liter
                quelle = "aktueller Benzinpreis"
            datum = str(d.get("datum") or "").strip()[:10] or logik._jetzt().strftime("%Y-%m-%d")
            datetime.date.fromisoformat(datum)
            alt = logik._finden("tankung", tid) if tid else None
            beleg_vorher = str(alt.get("beleg") or "") if alt is not None else ""
            andere = [t for t in logik._DB["tankungen"] if alt is None or t.get("id") != alt.get("id")]
            if not _wahr(d.get("trotzdem", False)):
                for t in andere:
                    if t.get("km_geschaetzt"):  # ohne Beleg nachgetragen: der km-Stand ist nur geschätzt
                        continue
                    if t.get("datum", "") < datum and int(t.get("km", 0)) > k:
                        return {
                            "ok": False,
                            "frage": True,
                            "fehler": "Am "
                            + logik._datum_de(t["datum"])
                            + " stand der "
                            + self.name_v
                            + " schon bei "
                            + logik._tsd(t["km"])
                            + " km – stimmt der km-Stand "
                            + logik._tsd(k)
                            + "?",
                        }
                    if t.get("datum", "") > datum and int(t.get("km", 0)) < k:
                        return {
                            "ok": False,
                            "frage": True,
                            "fehler": "Am "
                            + logik._datum_de(t["datum"])
                            + " stand der "
                            + self.name_v
                            + " erst bei "
                            + logik._tsd(t["km"])
                            + " km – stimmt der km-Stand "
                            + logik._tsd(k)
                            + "?",
                        }
            eintrag = {
                "datum": datum,
                "km": k,
                "liter": round(liter, 2),
                "preis_l": round(p, 3),
                "eur": round(b, 2),
                "voll": _wahr(d.get("voll", True)),
                "notiz": str(d.get("notiz") or "").strip(),
                "preis_quelle": quelle,
            }
            if beleg:
                eintrag["beleg"] = beleg
            if alt is not None:
                if abs(logik._zahl(alt.get("liter"), 0) - eintrag["liter"]) > 0.004:
                    alt.pop("geschaetzt", None)
                if int(alt.get("km") or 0) != k:
                    alt.pop("km_geschaetzt", None)
                alt.update(eintrag)
                if beleg == "":
                    alt.pop("beleg", None)
                neue_id = alt["id"]
            else:
                neue_id = logik._neue_id("t", datum + "T12:00:00", logik._DB["tankungen"])
                eintrag["id"] = neue_id
                logik._DB["tankungen"].append(eintrag)
            await self._nach_aenderung()
            if beleg is not None and beleg_vorher and beleg_vorher != beleg and self.tankbelege is not None:
                # ersetzter oder abgenommener Beleg: nicht als Vorschlag anbieten
                await self.tankbelege.abgenommen(beleg_vorher)
            elif beleg and self.tankbelege is not None:
                # weitere Belege desselben Paperless-Dokuments (doppelt hochgeladen) wegräumen
                await self.tankbelege.aufraeumen()
        except Exception as err:  # noqa: BLE001
            return antwort_fehler("Tankung nicht gespeichert: " + str(err))
        t = [x for x in logik._tankungen_auswerten(self._annahme_l100()) if x["id"] == neue_id]
        return {"ok": True, "id": neue_id, "tankung": logik._aus_tankung(t[0]) if t else None}

    async def aendern(self, d: dict[str, Any]) -> dict[str, Any]:
        """Fahrt oder Ladung ändern (auch für die Ladebelege)."""
        if not self.status["bereit"]:
            return antwort_fehler(TEXT_STARTET)
        art = str(d.get("art") or "")
        eid = str(d.get("id") or "")
        e = logik._finden(art, eid)
        if e is None:
            return antwort_fehler("Eintrag nicht gefunden – bitte neu laden.")
        try:
            if art == "fahrt":
                if d.get("von_name") is not None:
                    logik._setzen(e, "von_name", str(d["von_name"]).strip())
                if d.get("nach_name") is not None:
                    logik._setzen(e, "nach_name", str(d["nach_name"]).strip())
                if d.get("fahrer") is not None:
                    logik._setzen(e, "fahrer", str(d["fahrer"]).strip())
            else:
                if d.get("ort_name") is not None:
                    logik._setzen(e, "ort_name", str(d["ort_name"]).strip())
                if d.get("kwh") is not None:
                    logik._setzen_zahl(e, "kwh_eingetragen", d["kwh"])
                if d.get("preis_kwh") is not None:
                    logik._setzen_zahl(e, "preis_kwh", d["preis_kwh"])
                if d.get("betrag") is not None:
                    logik._setzen_zahl(e, "betrag", d["betrag"])
                if _wahr(d.get("preis_merken", False)) and e.get("preis_kwh") is not None:
                    c = self._ctx()
                    key = logik._ort_text(e.get("ort"), None, c["zl"], c["heim"])[1]
                    if key.startswith("zone."):
                        logik._DB.setdefault("zonenpreise", {})[key] = float(e["preis_kwh"])
                    elif key.startswith("ort:"):
                        for p in logik._DB.get("orte") or []:
                            if "ort:" + p["id"] == key:
                                p["preis_kwh"] = float(e["preis_kwh"])
                    else:
                        o = e.get("ort") or {}
                        if o.get("lat") is not None:
                            logik._ort_anlegen(
                                e.get("ort_name") or logik._ort_text(o, None, c["zl"], c["heim"])[0],
                                o["lat"],
                                o["lon"],
                                150,
                                float(e["preis_kwh"]),
                            )
                            # Der neue Ort trägt jetzt den Namen – ohne eigenen Namen gilt sein Preis auch für
                            # diese Ladung (mit eigenem Namen bliebe sie sonst ohne Preis).
                            e.pop("ort_name", None)
                    e.pop("preis_kwh", None)
            if d.get("notiz") is not None:
                logik._setzen(e, "notiz", str(d["notiz"]).strip())
            await self._nach_aenderung()
        except Exception as err:  # noqa: BLE001
            return antwort_fehler("Nicht geändert: " + str(err))
        return {"ok": True, "id": eid}

    async def _ort_benennen(self, d: dict[str, Any]) -> dict[str, Any]:
        n = str(d.get("name") or "").strip()
        if not n:
            return antwort_fehler("Bitte einen Namen angeben.")
        la = logik._zahl(d.get("lat"), None)
        lo = logik._zahl(d.get("lon"), None)
        if la is None or lo is None:
            return antwort_fehler("Für diesen Eintrag gibt es keine Koordinaten.")
        pr = None
        preis = d.get("preis_kwh")
        if preis is not None and str(preis).strip() not in ["", "None"]:
            try:
                pr = float(str(preis).replace(",", "."))
            except ValueError:
                return antwort_fehler("Der Preis je kWh ist keine Zahl.")
        for p in logik._DB.get("orte") or []:
            dist = logik._abstand_m(la, lo, p["lat"], p["lon"])
            if dist is not None and dist <= logik._zahl(p.get("radius"), 150.0):
                p["name"] = n
                if pr is not None:
                    p["preis_kwh"] = pr
                await self._nach_aenderung()
                return {"ok": True, "ort": p, "neu": False}
        p = logik._ort_anlegen(n, la, lo, logik._zahl(d.get("radius"), 150.0), pr)
        await self._nach_aenderung()
        return {"ok": True, "ort": p, "neu": True}

    async def _loeschen(self, d: dict[str, Any]) -> dict[str, Any]:
        art = str(d.get("art") or "")
        eid = str(d.get("id") or "")
        schluessel = {"fahrt": "fahrten", "ladung": "ladungen", "tankung": "tankungen", "ort": "orte"}.get(art)
        if schluessel is None:
            return antwort_fehler("Unbekannte Art: " + art)
        vorher = len(logik._DB[schluessel])
        weg = [x for x in logik._DB[schluessel] if x.get("id") == eid]
        logik._DB[schluessel] = [x for x in logik._DB[schluessel] if x.get("id") != eid]
        if len(logik._DB[schluessel]) == vorher:
            return antwort_fehler("Eintrag nicht gefunden.")
        await self._nach_aenderung()
        if art == "tankung" and self.tankbelege is not None:
            for x in weg:
                await self.tankbelege.abgenommen(str(x.get("beleg") or ""))
        return {"ok": True, "geloescht": eid}

    async def _einstellungen(self, d: dict[str, Any]) -> dict[str, Any]:
        e = logik._DB.setdefault("einstellungen", dict(logik.EINSTELLUNGEN_START))
        try:
            sonne_ct = d.get("sonne_ct")
            if sonne_ct is not None and str(sonne_ct).strip() != "":
                e["sonne_eur_kwh"] = round(max(0.0, float(str(sonne_ct).replace(",", "."))) / 100.0, 4)
            neu_osm = False
            if d.get("adressen_osm") is not None:
                neu_osm = _wahr(d["adressen_osm"]) and not e.get("adressen_osm")
                e["adressen_osm"] = _wahr(d["adressen_osm"])
            key = str(d.get("ortpreis_key") or "").strip()
            if key:
                ortpreis = d.get("ortpreis")
                s = str(ortpreis if ortpreis is not None else "").strip().replace(",", ".")
                wert = None if s in ["", "None", "none"] else float(s)
                if key.startswith("zone."):
                    if wert is None:
                        logik._DB.setdefault("zonenpreise", {}).pop(key, None)
                    else:
                        logik._DB.setdefault("zonenpreise", {})[key] = wert
                elif key.startswith("ort:"):
                    for p in logik._DB.get("orte") or []:
                        if "ort:" + p["id"] == key:
                            if wert is None:
                                p.pop("preis_kwh", None)
                            else:
                                p["preis_kwh"] = wert
        except ValueError as err:
            return antwort_fehler("Einstellungen nicht gespeichert: " + str(err))
        await self._nach_aenderung()
        if neu_osm:
            self.entry.async_create_background_task(self.hass, self._adressen_nachholen(), "fahrtenbuch_adressen")
        return {"ok": True, "einstellungen": e}

    def _tage(self, d: dict[str, Any]) -> int:
        return max(1, min(VERLAUF_TAGE_MAX, int(logik._zahl(d.get("tage"), VERLAUF_TAGE))))

    async def _nachtragen_dienst(self, d: dict[str, Any]) -> dict[str, Any]:
        try:
            async with self._sperre:
                erg = await self._nachtragen(self._tage(d), False)
                await self._nach_aenderung()
        except Exception as err:  # noqa: BLE001
            return antwort_fehler("Nicht nachgetragen: " + str(err))
        return dict(erg, ok=True)

    async def _neu_aufbauen(self, d: dict[str, Any]) -> dict[str, Any]:
        async with self._sperre:
            vorher = (list(logik._DB["fahrten"]), list(logik._DB["ladungen"]), json.loads(json.dumps(logik._Z)))
            try:
                t = self._tage(d)
                grenze = logik._jetzt() - datetime.timedelta(days=t)
                eigen = {}
                for x in logik._DB["fahrten"] + logik._DB["ladungen"]:
                    felder = {k: x[k] for k in EIGENE_FELDER if x.get(k) is not None}
                    if felder:
                        eigen[x["id"]] = felder
                logik._DB["fahrten"] = [x for x in logik._DB["fahrten"] if (logik._dt(x.get("t0")) or grenze) < grenze]
                logik._DB["ladungen"] = [
                    x for x in logik._DB["ladungen"] if (logik._dt(x.get("t0")) or grenze) < grenze
                ]
                erg = await self._nachtragen(t, True)
                wieder = 0
                for x in logik._DB["fahrten"] + logik._DB["ladungen"]:
                    if x["id"] in eigen:
                        x.update(eigen[x["id"]])
                        wieder = wieder + 1
            except Exception as err:  # noqa: BLE001
                # nichts verlieren: alten Stand zurück
                logik._DB["fahrten"], logik._DB["ladungen"] = vorher[0], vorher[1]
                logik._Z.clear()
                logik._Z.update(vorher[2])
                return antwort_fehler("Nicht neu aufgebaut: " + str(err))
            await self._zustand_speichern()
            await self._nach_aenderung()
        return dict(erg, ok=True, eigene_angaben_uebernommen=wieder)
