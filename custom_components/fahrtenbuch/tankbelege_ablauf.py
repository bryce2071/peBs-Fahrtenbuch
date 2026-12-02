"""Tankbelege: Foto oder PDF eines Tankbelegs an eine Tankung hängen, in Paperless-ngx ablegen und auslesen.

Ablauf
- Die Karte lädt den Beleg über ``POST /api/fahrtenbuch/beleg`` hoch (nur angemeldet). Er liegt danach unter
  ``<config>/fahrtenbuch/belege/<id>.<endung>`` – bewusst nicht unter ``www/`` – und ist nur angemeldet über
  ``GET /api/fahrtenbuch/beleg/<id>`` abrufbar (die Karte nutzt ihren Zugang bzw. einen signierten Pfad).
- Ist die Integration Paperless-ngx eingerichtet, geht der Beleg mit deren Zugang (URL, Token) an Paperless
  (``/api/documents/post_document/``, Titel „Tankbeleg <Auto> <Datum>“). Hat Paperless ihn gelesen, holt das
  Fahrtenbuch den erkannten Text und liest Liter, €/l, Betrag, Datum und Tankstelle (``tankbelege.werte_lesen``).
  Meldet Paperless, dass es den Beleg schon hat, wird das vorhandene Dokument gelesen.
- Den Stand fragt die Karte über ``GET /api/fahrtenbuch/beleg/<id>/stand`` ab. Er steht je Beleg in
  ``<config>/fahrtenbuch/tankbelege.json``; ein durch einen Neustart unterbrochener Lauf geht danach weiter.
- Gespeicherte Tankungen ändert das Auslesen nie: Die Karte trägt die Werte in die offene Maske ein bzw. bietet sie
  beim Bearbeiten zum Übernehmen an.
- Belege, die nach 2 Tagen an keiner Tankung hängen (Tankung gelöscht, Beleg ersetzt oder Maske abgebrochen), werden
  gelöscht. In Paperless bleiben sie.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import os
import secrets
import time
from typing import Any

import aiohttp
from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.start import async_at_started

from . import logik, speicher, tankbelege
from .const import (
    DOMAIN,
    ORDNER,
    PAPERLESS_ABSTAND_S,
    PAPERLESS_DOMAIN,
    PAPERLESS_SUCHE,
    PAPERLESS_WARTEN_S,
    TANKBELEG_AUFRAEUMEN_H,
    TANKBELEG_MAX_BYTES,
    TANKBELEG_URL,
    TANKBELEGE_DATEI,
    TANKBELEGE_ORDNER,
)

_LOGGER = logging.getLogger(__name__)

IN_ARBEIT = ("senden", "lesen")
PL_HOCHLADEN = "/api/documents/post_document/"
PL_AUFGABEN = "/api/tasks/"
PL_DOKUMENTE = "/api/documents/"
FEHLER_HINTEREINANDER = 10  # so oft darf das Nachsehen hintereinander scheitern


class Tankbelege:
    """Hält die Tankbelege, gibt sie an Paperless und liest die Werte aus."""

    def __init__(self, kern: Any) -> None:
        self.kern = kern
        self.hass: HomeAssistant = kern.hass
        self.belege: dict[str, dict[str, Any]] = {}
        self.abstand_s = PAPERLESS_ABSTAND_S
        self.warten_s = PAPERLESS_WARTEN_S
        self._laeufe: set[str] = set()
        self._schreiben = asyncio.Lock()
        self._abmelden: list[Any] = []

    def _datei(self) -> str:
        return self.hass.config.path(ORDNER, TANKBELEGE_DATEI)

    def _ordner(self) -> str:
        return self.hass.config.path(ORDNER, TANKBELEGE_ORDNER)

    # ------------------------------------------------------------ Start und Ende

    async def async_start(self) -> None:
        daten = await self.hass.async_add_executor_job(speicher.json_lesen, self._datei())
        roh = daten.get("belege") if isinstance(daten.get("belege"), dict) else {}
        self.belege = {k: dict(v) for k, v in roh.items() if tankbelege.ID_RE.match(str(k)) and isinstance(v, dict)}
        self._abmelden.append(async_at_started(self.hass, self._gestartet))

    @callback
    def async_stop(self) -> None:
        """Hintergrundläufe beendet Home Assistant mit dem Eintrag; ein unterbrochener Lauf geht nach dem Start weiter."""
        while self._abmelden:
            abmelden = self._abmelden.pop()
            if callable(abmelden):
                abmelden()

    @callback
    def _gestartet(self, _hass: HomeAssistant | None = None) -> None:
        for bid, b in self.belege.items():
            if b.get("status") in IN_ARBEIT:
                self._starten(bid)
        self.kern.entry.async_create_background_task(self.hass, self._aufraeumen(), "fahrtenbuch_tankbelege_aufraeumen")

    async def _speichern(self) -> None:
        async with self._schreiben:
            text = json.dumps({"version": 1, "belege": self.belege}, ensure_ascii=False, indent=1)
            await self.hass.async_add_executor_job(speicher.daten_schreiben_einfach, self._datei(), text)

    async def _setzen(self, bid: str, **werte: Any) -> None:
        b = self.belege.get(bid)
        if b is None:
            return
        for k, v in werte.items():
            if v is None:
                b.pop(k, None)
            else:
                b[k] = v
        b["geaendert"] = logik._jetzt().isoformat(timespec="seconds")
        await self._speichern()

    # ------------------------------------------------------------ Paperless-Zugang

    def paperless(self) -> dict[str, Any] | None:
        """Zugang aus der Integration Paperless-ngx (URL, Token, Zertifikat prüfen) oder None."""
        eintraege = sorted(
            self.hass.config_entries.async_entries(PAPERLESS_DOMAIN),
            key=lambda e: getattr(e, "state", None) is not ConfigEntryState.LOADED,
        )
        for e in eintraege:
            if getattr(e, "disabled_by", None):
                continue
            d = dict(getattr(e, "data", None) or {})
            url = str(d.get("url") or "").strip().rstrip("/")
            token = str(d.get("api_key") or d.get("token") or "").strip()
            if url and token:
                return {"url": url, "token": token, "ssl": bool(d.get("verify_ssl", True))}
        return None

    # ------------------------------------------------------------ Für die Karte

    def stand(self, bid: str) -> dict[str, Any] | None:
        b = self.belege.get(bid)
        if b is None:
            return None
        aus: dict[str, Any] = {
            "id": bid,
            "typ": b.get("typ") or "",
            "datum": b.get("datum") or "",
            "status": b.get("status") or "lokal",
            "fehler": b.get("fehler") or "",
            "werte": b.get("werte") or {},
            "paperless_id": b.get("paperless_id"),
            "doppelt": bool(b.get("doppelt")),
        }
        z = self.paperless() if b.get("paperless_id") else None
        if z is not None:
            aus["paperless_link"] = f"{z['url']}/documents/{b['paperless_id']}/details"
        return aus

    def datei(self, bid: str) -> tuple[str, str, str] | None:
        """(Pfad, Dateiart, Dateiname zum Herunterladen) oder None."""
        b = self.belege.get(str(bid))
        if b is None or not tankbelege.ID_RE.match(str(bid)):
            return None
        endung = tankbelege.TYPEN.get(b.get("typ") or "", "bin")
        return os.path.join(self._ordner(), b["datei"]), b.get("typ") or "", f"tankbeleg-{b.get('datum') or bid}.{endung}"

    async def hochladen(self, inhalt: bytes, typ: str, name: str, datum: str) -> dict[str, Any]:
        """Beleg speichern und (falls eingerichtet) an Paperless geben. Antwort für die Karte."""
        typ = str(typ or "").split(";")[0].strip().lower()
        if typ == "image/jpg":
            typ = "image/jpeg"
        if typ not in tankbelege.TYPEN:
            typ = tankbelege.typ_aus_inhalt(inhalt) or typ
        if not inhalt:
            return {"ok": False, "fehler": "Die Datei ist leer."}
        if typ not in tankbelege.TYPEN:
            return {"ok": False, "fehler": "Bitte ein Foto (JPG, PNG) oder ein PDF wählen."}
        if len(inhalt) > TANKBELEG_MAX_BYTES:
            return {"ok": False, "fehler": f"Die Datei ist zu groß (höchstens {TANKBELEG_MAX_BYTES // 1024 // 1024} MB)."}
        jetzt = logik._jetzt()
        bid = "b" + jetzt.strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(3)
        dateiname = f"{bid}.{tankbelege.TYPEN[typ]}"
        try:
            tag = datetime.date.fromisoformat(str(datum or "")[:10]).isoformat()
        except ValueError:
            tag = jetzt.date().isoformat()
        await self.hass.async_add_executor_job(
            speicher.datei_schreiben, os.path.join(self._ordner(), dateiname), bytes(inhalt)
        )
        zugang = self.paperless()
        self.belege[bid] = {
            "datei": dateiname,
            "typ": typ,
            "groesse": len(inhalt),
            "name": str(name or "")[:120],
            "datum": tag,
            "erstellt": jetzt.isoformat(timespec="seconds"),
            "status": "senden" if zugang else "lokal",
        }
        await self._aufraeumen(speichern=False)
        await self._speichern()
        if zugang:
            self._starten(bid)
        return {"ok": True, "beleg": self.stand(bid)}

    async def _aufraeumen(self, speichern: bool = True) -> int:
        """Belege löschen, die seit 2 Tagen an keiner Tankung hängen (in Paperless bleiben sie)."""
        if not self.kern.status.get("bereit"):
            return 0
        benutzt = {str(t.get("beleg")) for t in logik._DB.get("tankungen") or [] if t.get("beleg")}
        grenze = logik._jetzt() - datetime.timedelta(hours=TANKBELEG_AUFRAEUMEN_H)
        weg = []
        for bid, b in self.belege.items():
            if bid in benutzt or bid in self._laeufe:
                continue
            erstellt = logik._dt(b.get("erstellt"))
            if erstellt is not None and erstellt < grenze:
                weg.append(bid)
        for bid in weg:
            b = self.belege.pop(bid)
            await self.hass.async_add_executor_job(speicher.datei_loeschen, os.path.join(self._ordner(), b["datei"]))
        if weg:
            _LOGGER.debug("Tankbelege: %s nicht verwendete Belege gelöscht", len(weg))
            if speichern:
                await self._speichern()
        return len(weg)

    # ------------------------------------------------------------ Paperless

    def _starten(self, bid: str) -> None:
        if bid in self._laeufe:
            return
        self._laeufe.add(bid)
        self.kern.entry.async_create_background_task(self.hass, self._lauf(bid), f"fahrtenbuch_tankbeleg_{bid}")

    async def _lauf(self, bid: str) -> None:
        try:
            await self._paperless(bid)
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001 – Fehler gehören an den Beleg, nicht ins Leere
            _LOGGER.exception("Tankbeleg %s: Paperless-Ablauf gescheitert", bid)
            await self._setzen(bid, status="fehler", fehler="Unerwarteter Fehler: " + str(err)[:150])
        finally:
            self._laeufe.discard(bid)

    async def _paperless(self, bid: str) -> None:
        b = self.belege.get(bid)
        if b is None:
            return
        z = self.paperless()
        if z is None:
            await self._setzen(bid, status="lokal", task=None)
            return
        sitzung = async_get_clientsession(self.hass, verify_ssl=z["ssl"])
        kopf = {"Authorization": f"Token {z['token']}", "Accept": "application/json"}
        task = str(b.get("task") or "")
        if not task:
            task = await self._senden(bid, b, z, sitzung, kopf)
            if not task:
                return
        erg = await self._warten(bid, z, sitzung, kopf, task)
        if erg is None:
            return
        try:
            async with sitzung.get(
                f"{z['url']}{PL_DOKUMENTE}{erg['dokument']}/",
                params={"fields": "id,title,content"},
                headers=kopf,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as r:
                if r.status >= 400:
                    text = await r.text()
                    await self._setzen(bid, status="fehler", fehler=tankbelege.http_fehler(r.status, text), task=None)
                    return
                dok = await r.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            await self._setzen(bid, status="fehler", fehler=f"Paperless nicht erreichbar ({str(err)[:100]}).", task=None)
            return
        inhalt = str((dok or {}).get("content") or "") if isinstance(dok, dict) else ""
        werte = tankbelege.werte_lesen(inhalt, logik._jetzt().date())
        await self._setzen(
            bid,
            status="fertig",
            paperless_id=erg["dokument"],
            doppelt=True if erg.get("doppelt") else None,
            werte=werte,
            zeichen=len(inhalt),
            fehler=None,
            task=None,
        )
        _LOGGER.debug("Tankbeleg %s gelesen (Paperless %s): %s", bid, erg["dokument"], werte)

    async def _senden(
        self, bid: str, b: dict[str, Any], z: dict[str, Any], sitzung: Any, kopf: dict[str, str]
    ) -> str | None:
        pfad = os.path.join(self._ordner(), b["datei"])
        inhalt = await self.hass.async_add_executor_job(speicher.datei_lesen_bytes, pfad)
        if not inhalt:
            await self._setzen(bid, status="fehler", fehler="Die Belegdatei fehlt.")
            return None
        endung = tankbelege.TYPEN.get(b.get("typ") or "", "bin")
        form = aiohttp.FormData()
        form.add_field("document", inhalt, filename=f"tankbeleg-{b['datum']}.{endung}", content_type=b["typ"])
        form.add_field("title", f"Tankbeleg {self.kern.name_v} {logik._datum_de(b['datum'])}")
        form.add_field("created", f"{b['datum']}T12:00:00")
        try:
            async with sitzung.post(
                z["url"] + PL_HOCHLADEN, data=form, headers=kopf, timeout=aiohttp.ClientTimeout(total=120)
            ) as r:
                text = await r.text()
                if r.status >= 400:
                    await self._setzen(bid, status="fehler", fehler=tankbelege.http_fehler(r.status, text))
                    return None
        except (aiohttp.ClientError, TimeoutError) as err:
            await self._setzen(bid, status="fehler", fehler=f"Paperless nicht erreichbar ({str(err)[:100]}).")
            return None
        task = tankbelege.task_id_aus(text)
        if not task:
            await self._setzen(bid, status="fehler", fehler="Paperless hat den Beleg ohne Aufgabe angenommen.")
            return None
        await self._setzen(bid, status="lesen", task=task, gesendet=logik._jetzt().isoformat(timespec="seconds"))
        return task

    async def _warten(
        self, bid: str, z: dict[str, Any], sitzung: Any, kopf: dict[str, str], task: str
    ) -> dict[str, Any] | None:
        """Bis Paperless den Beleg verarbeitet hat: {"dokument": id, "doppelt": …} oder None (Fehler gesetzt)."""
        ende = time.monotonic() + self.warten_s
        fehler_n = 0
        while True:
            await asyncio.sleep(self.abstand_s)
            try:
                async with sitzung.get(
                    z["url"] + PL_AUFGABEN,
                    params={"task_id": task},
                    headers=kopf,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as r:
                    if r.status in (401, 403):
                        text = await r.text()
                        await self._setzen(bid, status="fehler", fehler=tankbelege.http_fehler(r.status, text), task=None)
                        return None
                    if r.status >= 400:
                        raise aiohttp.ClientError(f"HTTP {r.status}")
                    antwort = await r.json(content_type=None)
                erg = tankbelege.task_auswerten(antwort, task)
                fehler_n = 0
            except (aiohttp.ClientError, TimeoutError, ValueError) as err:
                fehler_n += 1
                if fehler_n >= FEHLER_HINTEREINANDER:
                    await self._setzen(bid, status="fehler", fehler=f"Paperless nicht erreichbar ({str(err)[:100]}).")
                    return None
                erg = {"status": "laeuft"}
            if erg["status"] == "fertig":
                return erg
            if erg["status"] == "fehler":
                await self._setzen(bid, status="fehler", fehler="Paperless: " + str(erg.get("fehler") or ""), task=None)
                return None
            if time.monotonic() > ende:
                await self._setzen(
                    bid,
                    status="fehler",
                    fehler="Paperless hat den Beleg noch nicht fertig gelesen – er ist trotzdem gespeichert.",
                )
                return None

    # ------------------------------------------------------------ Dienst zum Testen

    async def async_dienst(self, name: str, daten: dict[str, Any]) -> dict[str, Any]:
        if name == "tankbelege_erkunden":
            return await self._erkunden(daten)
        return {"ok": False, "fehler": "Unbekannter Dienst: " + name}

    async def _erkunden(self, daten: dict[str, Any]) -> dict[str, Any]:
        """Belege in Paperless suchen und zeigen, was erkannt würde (ändert nichts)."""
        z = self.paperless()
        if z is None:
            return {"ok": False, "fehler": "Die Integration Paperless-ngx ist nicht eingerichtet."}
        max_n = max(1, min(25, int(logik._zahl(daten.get("max_n"), 5))))
        suche = str(daten.get("suche") or "").strip() or PAPERLESS_SUCHE
        mit_text = logik._ja(daten.get("mit_text", False))
        sitzung = async_get_clientsession(self.hass, verify_ssl=z["ssl"])
        kopf = {"Authorization": f"Token {z['token']}", "Accept": "application/json"}
        try:
            async with sitzung.get(
                z["url"] + PL_DOKUMENTE,
                params={"query": suche, "page_size": str(max_n), "fields": "id,title,created,content"},
                headers=kopf,
                timeout=aiohttp.ClientTimeout(total=60),
            ) as r:
                if r.status >= 400:
                    return {"ok": False, "fehler": tankbelege.http_fehler(r.status, await r.text())}
                antwort = await r.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            return {"ok": False, "fehler": f"Paperless nicht erreichbar ({str(err)[:100]})."}
        liste = antwort.get("results") if isinstance(antwort, dict) else antwort
        aus = []
        heute = logik._jetzt().date()
        for d in (liste if isinstance(liste, list) else [])[:max_n]:
            if not isinstance(d, dict):
                continue
            text = str(d.get("content") or "")
            eintrag = {
                "id": d.get("id"),
                "titel": d.get("title"),
                "erstellt": d.get("created"),
                "werte": tankbelege.werte_lesen(text, heute),
            }
            if mit_text:
                eintrag["text"] = text[:3000]
            aus.append(eintrag)
        return {
            "ok": True,
            "treffer": antwort.get("count") if isinstance(antwort, dict) else len(aus),
            "suche": suche,
            "belege": aus,
        }


# ---------------------------------------------------------------- HTTP-Schnittstelle für die Karte


def _verwalter(hass: HomeAssistant) -> Tankbelege | None:
    for eintrag in hass.config_entries.async_entries(DOMAIN):
        if eintrag.state is ConfigEntryState.LOADED:
            tb = getattr(eintrag.runtime_data, "tankbelege", None)
            if tb is not None:
                return tb
    return None


class _Ansicht(HomeAssistantView):
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass


class TankbelegHochladenAnsicht(_Ansicht):
    """POST: Beleg (Feld ``datei``, dazu ``datum``) hochladen."""

    url = TANKBELEG_URL
    name = "api:fahrtenbuch:tankbeleg"

    async def post(self, request: web.Request) -> web.Response:
        tb = _verwalter(self.hass)
        if tb is None:
            return self.json({"ok": False, "fehler": "Das Fahrtenbuch ist nicht geladen."}, status_code=503)
        daten = await request.post()
        datei = daten.get("datei")
        if datei is None or not hasattr(datei, "file"):
            return self.json({"ok": False, "fehler": "Keine Datei erhalten."}, status_code=400)
        inhalt = await self.hass.async_add_executor_job(datei.file.read, TANKBELEG_MAX_BYTES + 1)
        erg = await tb.hochladen(
            inhalt,
            str(getattr(datei, "content_type", "") or ""),
            str(getattr(datei, "filename", "") or ""),
            str(daten.get("datum") or ""),
        )
        return self.json(erg, status_code=200 if erg.get("ok") else 400)


class TankbelegDateiAnsicht(_Ansicht):
    """GET: Beleg selbst (Foto oder PDF)."""

    url = TANKBELEG_URL + "/{beleg_id}"
    name = "api:fahrtenbuch:tankbeleg:datei"

    async def get(self, request: web.Request, beleg_id: str) -> web.StreamResponse:
        tb = _verwalter(self.hass)
        gefunden = tb.datei(beleg_id) if tb is not None else None
        if gefunden is None or not await self.hass.async_add_executor_job(os.path.isfile, gefunden[0]):
            return web.Response(status=404, text="Beleg nicht gefunden")
        pfad, typ, name = gefunden
        return web.FileResponse(
            pfad,
            headers={
                "Content-Type": typ or "application/octet-stream",
                "Content-Disposition": f'inline; filename="{name}"',
                "Cache-Control": "private, max-age=86400",
            },
        )


class TankbelegStandAnsicht(_Ansicht):
    """GET: Stand des Belegs (Paperless, erkannte Werte)."""

    url = TANKBELEG_URL + "/{beleg_id}/stand"
    name = "api:fahrtenbuch:tankbeleg:stand"

    async def get(self, request: web.Request, beleg_id: str) -> web.Response:
        tb = _verwalter(self.hass)
        st = tb.stand(beleg_id) if tb is not None else None
        if st is None:
            return self.json({"ok": False, "fehler": "Beleg nicht gefunden."}, status_code=404)
        return self.json({"ok": True, "beleg": st})


def ansichten_anmelden(hass: HomeAssistant) -> None:
    for ansicht in (TankbelegHochladenAnsicht, TankbelegDateiAnsicht, TankbelegStandAnsicht):
        hass.http.register_view(ansicht(hass))
