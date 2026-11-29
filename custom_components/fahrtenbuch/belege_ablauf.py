"""Ladebelege: fehlende Ladepreise im Fahrtenbuch aus Laderechnungen im Postfach holen.

Ablauf wie in der früheren Pyscript-Fassung (pyscript/ladebelege.py):
- Hat eine Ladung unterwegs keinen Preis (nicht zuhause, nicht am Ort mit kostenlosem Laden), wird per IMAP nach
  Laderechnungen der letzten 75 Tage gesucht. Die Anmeldung kommt aus der IMAP-Integration (Gmail mit
  App-Passwort, die Suche nutzt die Gmail-Suche X-GM-RAW). Gelesen wird nur mit BODY.PEEK: nichts wird als gelesen
  markiert, verschoben oder gelöscht. Zugangsdaten werden nirgends gespeichert oder ausgegeben.
- Jede Rechnung wird nur einmal gelesen; die Ladevorgänge daraus stehen in ``<config>/fahrtenbuch/ladebelege.json``.
- Eindeutige Beträge (kWh passen ±35 %, mind. 3 kWh – oder ohne kWh genau ein Vorgang höchstens 1,5 h neben dem
  Start) werden samt kWh der Rechnung eingetragen (Notiz „Preis aus Rechnung …“, nur wenn noch keine Notiz da ist),
  sonst erscheinen sie als Vorschlag. Wurde ein eingetragener Preis später gelöscht, wird er nur noch vorgeschlagen.
- Läuft bei neuen Rechnungsmails (Ereignis ``imap_content``, 60 s gesammelt), täglich 07:20, 90 s nach dem Start
  und per Dienst. Anzeige: ``sensor.ladebelege`` (Attribut ``md``).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import datetime
import json
import logging
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.start import async_at_started

from . import belege, logik, speicher
from .const import (
    BELEGE_DATEI,
    BELEGE_MAIL_S,
    BELEGE_MAX_NEU,
    BELEGE_START_S,
    BELEGE_STATUS_DATEI,
    OPT_IMAP,
    ORDNER,
    PYSCRIPT_BELEGE_SPEICHER,
    SIGNAL_AKTUALISIERT,
    ZEIT_BELEGE,
)

_LOGGER = logging.getLogger(__name__)

STATUS_FELDER = ("erledigt", "vorschlaege", "offen", "anbieter", "rechnungen", "stand")
TEXT_KEIN_ZUGANG = "In Home Assistant ist kein Gmail-Zugang (IMAP-Integration) eingerichtet."


def _wahr(wert: Any) -> bool:
    if isinstance(wert, bool):
        return wert
    return logik._ja(wert)


def _jetzt_naiv() -> datetime.datetime:
    """Ortszeit ohne Zeitzone – wie die Zeitstempel der Pyscript-Fassung."""
    return logik._jetzt().replace(tzinfo=None)


def _leer() -> dict[str, Any]:
    return {"erledigt": {}, "vorschlaege": [], "offen": [], "anbieter": [], "rechnungen": 0, "stand": ""}


class Ladebelege:
    """Sucht Laderechnungen, gleicht sie mit den Ladungen unterwegs ab und trägt eindeutige Preise ein."""

    def __init__(self, kern: Any) -> None:
        self.kern = kern
        self.hass: HomeAssistant = kern.hass
        self.status: dict[str, Any] = _leer()
        self.anzeige: dict[str, Any] = {"wert": 0, "attribute": {}}
        self._lauf = asyncio.Lock()
        self._mail_timer: Callable[[], None] | None = None
        self._start_timer: Callable[[], None] | None = None
        self._abmelden: list[Callable[[], None]] = []

    def _pfad(self, name: str) -> str:
        return self.hass.config.path(ORDNER, name)

    # ------------------------------------------------------------ Start und Ende

    async def async_start(self) -> None:
        st = await self.hass.async_add_executor_job(speicher.json_lesen, self._pfad(BELEGE_STATUS_DATEI))
        if not st:
            st = self._aus_pyscript()
            if st:
                _LOGGER.info("Ladebelege: Stand der Pyscript-Fassung übernommen")
                await self._status_speichern_text(json.dumps(st, ensure_ascii=False))
        self.status = {**_leer(), **{k: st[k] for k in STATUS_FELDER if k in st}}
        self._anzeigen("", senden=False)
        self._abmelden.append(self.hass.bus.async_listen("imap_content", self._neue_mail))
        stunde, minute = ZEIT_BELEGE
        self._abmelden.append(async_track_time_change(self.hass, self._taeglich, hour=stunde, minute=minute, second=0))
        self._abmelden.append(async_at_started(self.hass, self._gestartet))

    @callback
    def async_stop(self) -> None:
        while self._abmelden:
            self._abmelden.pop()()
        for timer in (self._mail_timer, self._start_timer):
            if timer is not None:
                timer()
        self._mail_timer = None
        self._start_timer = None

    def _aus_pyscript(self) -> dict[str, Any]:
        """Stand der früheren Pyscript-Fassung (Zustand pyscript.ladebelege_speicher), falls noch vorhanden."""
        attrs: Any = None
        st = self.hass.states.get(PYSCRIPT_BELEGE_SPEICHER)
        if st is not None:
            attrs = st.attributes
        else:
            try:
                from homeassistant.helpers.restore_state import async_get as restore_daten  # noqa: PLC0415

                gespeichert = restore_daten(self.hass).last_states.get(PYSCRIPT_BELEGE_SPEICHER)
                if gespeichert is not None:
                    attrs = gespeichert.state.attributes
            except Exception:  # noqa: BLE001 – nur ein Komfort beim Umstieg
                attrs = None
        if not attrs:
            return {}
        try:
            daten = json.loads(json.dumps(dict(attrs), ensure_ascii=False, default=str))
        except (TypeError, ValueError):
            return {}
        return {k: daten[k] for k in STATUS_FELDER if k in daten}

    async def _status_speichern_text(self, text: str) -> None:
        await self.hass.async_add_executor_job(speicher.daten_schreiben_einfach, self._pfad(BELEGE_STATUS_DATEI), text)

    @callback
    def _gestartet(self, _hass: HomeAssistant | None = None) -> None:
        self._start_timer = async_call_later(self.hass, BELEGE_START_S, self._nach_start)

    async def _nach_start(self, _jetzt: datetime.datetime | None = None) -> None:
        self._start_timer = None
        await self.anstossen()

    async def _taeglich(self, _jetzt: datetime.datetime | None = None) -> None:
        await self.anstossen()

    @callback
    def _neue_mail(self, event: Event) -> None:
        absender = str(event.data.get("sender") or "").lower()
        betreff = str(event.data.get("subject") or "").lower()
        if not (belege.ABSENDER_RE.search(absender) or belege.BETREFF_RE.search(betreff)):
            return
        if self._mail_timer is not None:
            self._mail_timer()
        self._mail_timer = async_call_later(self.hass, BELEGE_MAIL_S, self._mail_faellig)

    async def _mail_faellig(self, _jetzt: datetime.datetime | None = None) -> None:
        self._mail_timer = None
        await self.anstossen()

    # ------------------------------------------------------------ Dienste

    async def async_dienst(self, name: str, daten: dict[str, Any]) -> dict[str, Any]:
        if name == "ladebelege_suchen":
            return await self.anstossen(False, _wahr(daten.get("probelauf", False)))
        if name == "ladebelege_uebernehmen":
            return await self.anstossen(True, False)
        if name == "ladebelege_erkunden":
            return await self._erkunden(daten)
        return {"ok": False, "fehler": "Unbekannter Dienst: " + name}

    async def _erkunden(self, daten: dict[str, Any]) -> dict[str, Any]:
        z = self._imap_zugang()
        if z is None:
            return {"ok": False, "fehler": "IMAP-Integration für Gmail fehlt."}
        max_n = max(1, min(25, int(logik._zahl(daten.get("max_n"), 5))))
        try:
            r = await self.hass.async_add_executor_job(
                belege.belege_holen, z, str(daten.get("suche") or "") or belege.SUCHE, [], max_n
            )
        except Exception as err:  # noqa: BLE001
            return {"ok": False, "fehler": "Gmail gerade nicht erreichbar (" + str(err)[:100] + ")"}
        return {"ok": True, "treffer": len(r["uids"]), "belege": r["neu"]}

    # ------------------------------------------------------------ Ablauf

    def _imap_zugang(self) -> dict[str, Any] | None:
        """Zugang aus der IMAP-Integration (gewählter Eintrag, sonst der erste mit Gmail-Server)."""
        wahl = str(self.kern.opt.get(OPT_IMAP) or "")
        for e in self.hass.config_entries.async_entries("imap"):
            d = e.data
            if (wahl and e.entry_id == wahl) or (not wahl and "gmail" in str(d.get("server", "")).lower()):
                return {
                    "server": d.get("server"),
                    "port": int(d.get("port", 993)),
                    "user": d.get("username"),
                    "pw": d.get("password"),
                }
        return None

    def _fb_ladungen(self) -> list[dict[str, Any]]:
        """Ladungen unterwegs dieses und des letzten Monats (neueste zuerst) mit Merker „offen“ = ohne Preis."""
        if not self.kern.status["bereit"]:
            raise ValueError("Fahrtenbuch startet noch – bitte gleich noch einmal.")
        a = logik._auswerten_n(self.kern._ctx())
        jetzt = _jetzt_naiv()
        monate = [jetzt.strftime("%Y-%m"), (jetzt.replace(day=1) - datetime.timedelta(days=1)).strftime("%Y-%m")]
        aus = []
        for m in monate:
            for roh in reversed(a["ladungen"]):
                if logik._monat(roh.get("t0")) != m:
                    continue
                lad = logik._aus_ladung(roh)
                if lad.get("art") == "zuhause":
                    continue
                offen = (
                    lad.get("eur") is None
                    and not lad.get("firma")
                    and lad.get("betrag_eingetragen") is None
                    and lad.get("preis_eingetragen") is None
                )
                aus.append(
                    {
                        "id": lad["id"],
                        "start": lad.get("start"),
                        "ende": lad.get("ende"),
                        "ort": lad.get("ort") or "",
                        "kwh": lad.get("kwh"),
                        "dc": bool(lad.get("dc")),
                        "notiz": lad.get("notiz") or "",
                        "offen": offen,
                    }
                )
        return aus

    async def _eintragen(self, e: dict[str, Any]) -> bool:
        daten: dict[str, Any] = {"art": "ladung", "id": e["id"], "betrag": e["beleg_eur"]}
        if e.get("beleg_kwh"):
            daten["kwh"] = e["beleg_kwh"]
        if not e.get("notiz"):
            daten["notiz"] = belege.notiz(e)
        try:
            r = await self.kern.aendern(daten)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Ladebelege: Eintragen fehlgeschlagen: %s", err)
            return False
        return bool(r and r.get("ok"))

    @callback
    def _anzeigen(self, fehler: str = "", senden: bool = True) -> None:
        vorschlaege = self.status.get("vorschlaege") or []
        self.anzeige = {
            "wert": len(vorschlaege),
            "attribute": {
                "md": belege.markdown(self.status, fehler),
                "vorschlaege": len(vorschlaege),
                "ohne_beleg": len(self.status.get("offen") or []),
                "eingetragen": len(self.status.get("erledigt") or {}),
                "fehler": fehler,
            },
        }
        if senden:
            async_dispatcher_send(self.hass, SIGNAL_AKTUALISIERT)

    async def _suchen(self, alle: bool = False, probe: bool = False) -> dict[str, Any]:
        erledigt = dict(self.status.get("erledigt") or {})
        try:
            ladungen = self._fb_ladungen()
        except Exception as err:  # noqa: BLE001
            if not probe:
                self._anzeigen("Fahrtenbuch: " + str(err)[:150])
            return {"ok": False, "fehler": str(err)[:200]}
        offen = [lad for lad in ladungen if lad["offen"]]
        pfad = self._pfad(BELEGE_DATEI)
        cache = await self.hass.async_add_executor_job(speicher.json_lesen, pfad)
        rechnungen = dict(cache.get("belege") or {})
        fehler = ""
        if offen:
            z = self._imap_zugang()
            if z is None:
                fehler = TEXT_KEIN_ZUGANG
            else:
                try:
                    r = await self.hass.async_add_executor_job(
                        belege.belege_holen, z, belege.SUCHE, list(rechnungen.keys()), BELEGE_MAX_NEU
                    )
                    aktuell = set(r["uids"])
                    vorher = len(rechnungen)
                    rechnungen = {k: v for k, v in rechnungen.items() if k in aktuell}
                    rechnungen.update(r["neu"])
                    if r["neu"] or len(rechnungen) != vorher:
                        text = json.dumps(
                            {"belege": rechnungen, "stand": _jetzt_naiv().isoformat(timespec="seconds")},
                            ensure_ascii=False,
                        )
                        await self.hass.async_add_executor_job(speicher.daten_schreiben_einfach, pfad, text)
                except Exception as err:  # noqa: BLE001
                    fehler = "Gmail gerade nicht erreichbar (" + str(err)[:100] + ")"
        erg = belege._abgleich(ladungen, rechnungen, list(erledigt.keys())) if offen else []
        if probe:
            return {
                "ok": not fehler,
                "fehler": fehler,
                "ohne_preis": len(offen),
                "rechnungen": len(rechnungen),
                "ergebnis": [
                    {
                        "id": e["id"],
                        "status": e["status"],
                        "kwh": e.get("kwh"),
                        "beleg_kwh": e.get("beleg_kwh"),
                        "beleg_eur": e.get("beleg_eur"),
                        "anbieter": e.get("anbieter"),
                        "vorgaenge": e.get("vorgaenge"),
                        "beleg_start": e.get("beleg_start"),
                    }
                    for e in erg
                ],
            }
        vorschlaege = []
        rest = []
        neu_ein = 0
        for e in erg:
            if (e["status"] == "sicher" or (alle and e["status"] == "vorschlag")) and await self._eintragen(e):
                e["zeit"] = _jetzt_naiv().isoformat(timespec="seconds")
                erledigt[e["id"]] = e
                neu_ein += 1
                continue
            if e["status"] == "offen":
                rest.append(e)
            else:
                vorschlaege.append(e)
        grenze = (_jetzt_naiv() - datetime.timedelta(days=45)).isoformat()
        erledigt = {k: v for k, v in erledigt.items() if v.get("zeit", "") >= grenze}
        mit = [b for b in rechnungen.values() if b.get("sitzungen")]
        anbieter = sorted({b.get("anbieter") or "" for b in mit})
        self.status = {
            "erledigt": erledigt,
            "vorschlaege": vorschlaege,
            "offen": rest,
            "anbieter": anbieter,
            "rechnungen": len(mit),
            "stand": _jetzt_naiv().isoformat(timespec="seconds"),
        }
        await self._status_speichern_text(json.dumps(self.status, ensure_ascii=False, default=str))
        self._anzeigen(fehler)
        return {
            "ok": not fehler,
            "fehler": fehler,
            "ohne_preis": len(offen),
            "eingetragen": neu_ein,
            "vorschlaege": len(vorschlaege),
            "ohne_beleg": len(rest),
            "rechnungen": len(mit),
        }

    async def anstossen(self, alle: bool = False, probe: bool = False) -> dict[str, Any]:
        """Eine Suche – läuft schon eine, wird gewartet."""
        async with self._lauf:
            try:
                return await self._suchen(alle, probe)
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("Ladebelege: %s", err)
                if not probe:
                    self._anzeigen("Fehler beim Suchen: " + str(err)[:150])
                return {"ok": False, "fehler": str(err)[:200]}
