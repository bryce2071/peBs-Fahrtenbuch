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
- Neue Belege in Paperless (z. B. E-Belege der Tankstellen-App, per Mail in Paperless): 2 min nach dem Start und alle
  20 min liest das Fahrtenbuch die Dokumente der letzten 3 Tage (beim allerersten Mal 14). Geht Liter × Preis = Betrag
  auf, ist es ein Tankbeleg: Gibt es dazu eine Tankung (±1 Tag, gleiche Liter) ohne Beleg, wird er angehängt (Werte
  bleiben), sonst wird er als Tankung vorgeschlagen. Eigene Uploads („Tankbeleg …“) und geprüfte Dokumente zählen
  nicht noch einmal. Ein Beleg, der älter als 60 Tage ist, wird nur noch an eine passende Tankung gehängt, nicht mehr
  als neue Tankung vorgeschlagen (ab 1.13.2 – z. B. alte Quittungen aus dem Altbestand, die peBs Assistent schickt).
- Vorschläge im Tab „Tanken“: Belege ohne Tankung – aus Paperless und eigene Uploads, deren Tankung nicht gespeichert
  wurde (ab 10 min, z. B. weil die App die Maske geschlossen hat). Verworfen, abgenommen oder mit der Tankung gelöscht
  werden sie gelöscht, sonst nach 60 Tagen. In Paperless bleiben sie.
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
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.start import async_at_started

from . import logik, speicher, tankbelege
from .const import (
    DOMAIN,
    ORDNER,
    PAPERLESS_ABSTAND_S,
    PAPERLESS_DOMAIN,
    PAPERLESS_SUCHE,
    PAPERLESS_WARTEN_S,
    TANKBELEG_DUBLETTEN_MAX,
    TANKBELEG_GEPRUEFT_MAX,
    TANKBELEG_MAX_BYTES,
    TANKBELEG_SUCHE_MIN,
    TANKBELEG_SUCHE_START_S,
    TANKBELEG_SUCHE_TAGE,
    TANKBELEG_SUCHE_TAGE_ERST,
    TANKBELEG_UPLOAD_VORSCHLAG_MIN,
    TANKBELEG_ALTER_TAGE,
    TANKBELEG_URL,
    TANKBELEG_VORSCHLAG_TAGE,
    TANKBELEGE_DATEI,
    TANKBELEGE_ORDNER,
)

_LOGGER = logging.getLogger(__name__)

IN_ARBEIT = ("senden", "lesen")
PL_HOCHLADEN = "/api/documents/post_document/"
PL_AUFGABEN = "/api/tasks/"
PL_DOKUMENTE = "/api/documents/"
FEHLER_HINTEREINANDER = 10  # so oft darf das Nachsehen hintereinander scheitern
FERTIG = ("fertig", "lokal", "fehler")  # Belege, die als Vorschlag taugen
SEITEN_MAX = 8  # Paperless-Seiten je Suche (je 25 Dokumente)
EIGENER_TITEL = "Tankbeleg "  # so beginnen die Titel der selbst hochgeladenen Belege


class PaperlessFehler(Exception):
    """Paperless hat eine Anfrage abgelehnt oder war nicht erreichbar."""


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
        self.suche: dict[str, Any] = {"seit": "", "geprueft": [], "abgelehnt": [], "nicht_doppelt": [],
                                      "dubletten": []}
        self._such_sperre = asyncio.Lock()
        self._start_timer: Any = None
        self._neu_zuletzt: int | None = None

    def _datei(self) -> str:
        return self.hass.config.path(ORDNER, TANKBELEGE_DATEI)

    def _ordner(self) -> str:
        return self.hass.config.path(ORDNER, TANKBELEGE_ORDNER)

    # ------------------------------------------------------------ Start und Ende

    async def async_start(self) -> None:
        daten = await self.hass.async_add_executor_job(speicher.json_lesen, self._datei())
        roh = daten.get("belege") if isinstance(daten.get("belege"), dict) else {}
        self.belege = {k: dict(v) for k, v in roh.items() if tankbelege.ID_RE.match(str(k)) and isinstance(v, dict)}
        suche = daten.get("suche") if isinstance(daten.get("suche"), dict) else {}
        self.suche = {
            "seit": str(suche.get("seit") or ""),
            "geprueft": [n for n in suche.get("geprueft") or [] if isinstance(n, int)][-TANKBELEG_GEPRUEFT_MAX:],
            "abgelehnt": [n for n in suche.get("abgelehnt") or [] if isinstance(n, int)][-TANKBELEG_GEPRUEFT_MAX:],
            # ab 1.17.0: von selbst aussortierte Dubletten (Meldungen für den peBs Assistenten) und Zurückgeholtes
            "nicht_doppelt": [n for n in suche.get("nicht_doppelt") or [] if isinstance(n, int)][-TANKBELEG_GEPRUEFT_MAX:],
            "dubletten": [m for m in suche.get("dubletten") or [] if isinstance(m, dict) and isinstance(m.get("pid"), int)
                          ][-TANKBELEG_DUBLETTEN_MAX:],
        }
        self._abmelden.append(async_at_started(self.hass, self._gestartet))

    @callback
    def async_stop(self) -> None:
        """Hintergrundläufe beendet Home Assistant mit dem Eintrag; ein unterbrochener Lauf geht nach dem Start weiter."""
        while self._abmelden:
            abmelden = self._abmelden.pop()
            if callable(abmelden):
                abmelden()
        if self._start_timer is not None:
            self._start_timer()
            self._start_timer = None

    @callback
    def _gestartet(self, _hass: HomeAssistant | None = None) -> None:
        for bid, b in self.belege.items():
            if b.get("status") in IN_ARBEIT:
                self._starten(bid)
        self.kern.entry.async_create_background_task(self.hass, self._aufraeumen(), "fahrtenbuch_tankbelege_aufraeumen")
        self._start_timer = async_call_later(self.hass, TANKBELEG_SUCHE_START_S, self._suche_faellig)
        self._abmelden.append(
            async_track_time_interval(
                self.hass, self._suche_faellig, datetime.timedelta(minutes=TANKBELEG_SUCHE_MIN)
            )
        )

    async def _suche_faellig(self, _jetzt: datetime.datetime | None = None) -> None:
        self._start_timer = None
        if self.paperless() is None:
            self._melden()
            return
        try:
            erg = await self.suchen()
        except Exception:  # noqa: BLE001 – die nächste Suche kommt bestimmt
            _LOGGER.exception("Tankbelege: Suche in Paperless gescheitert")
            return
        if not erg.get("ok"):
            _LOGGER.debug("Tankbelege: Suche in Paperless: %s", erg.get("fehler"))

    async def _speichern(self) -> None:
        async with self._schreiben:
            text = json.dumps({"version": 1, "belege": self.belege, "suche": self.suche}, ensure_ascii=False, indent=1)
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
            "quelle": "upload",
        }
        await self._aufraeumen(speichern=False)
        await self._speichern()
        if zugang:
            self._starten(bid)
        return {"ok": True, "beleg": self.stand(bid)}

    def _benutzt(self) -> set[str]:
        """Belege, die an einer Tankung hängen."""
        return {str(t.get("beleg")) for t in logik._DB.get("tankungen") or [] if t.get("beleg")}

    def _merkmale(self, b: dict[str, Any]) -> set[tuple[Any, ...]]:
        """Woran derselbe Beleg zu erkennen ist: Paperless-Dokument oder Datum, Liter und Betrag."""
        aus: set[tuple[Any, ...]] = set()
        if b.get("paperless_id"):
            aus.add(("p", b["paperless_id"]))
        w = b.get("werte") or {}
        if tankbelege._dok_id(b.get("paperless_id")) in self.suche["nicht_doppelt"]:
            return aus  # zurückgeholt: gilt nicht mehr wegen gleicher Werte als doppelt
        if w.get("liter") and w.get("betrag"):
            tag = str(w.get("datum") or b.get("datum") or "")
            aus.add(("w", tag, round(float(w["liter"]), 2), round(float(w["betrag"]), 2)))
        return aus

    def _doppelt(self, benutzt: set[str]) -> set[str]:
        """Belege ohne Tankung, die es schon an einer Tankung oder als neueren Beleg gibt – z. B. derselbe Beleg
        mehrmals hochgeladen (Paperless legt dann jedes Mal ein eigenes Dokument an)."""
        bekannt: set[tuple[Any, ...]] = set()
        for bid in benutzt:
            if bid in self.belege:
                bekannt |= self._merkmale(self.belege[bid])
        doppelt = set()
        for bid in sorted(self.belege, key=lambda x: str(self.belege[x].get("erstellt") or ""), reverse=True):
            if bid in benutzt:
                continue
            merkmale = self._merkmale(self.belege[bid])
            if merkmale & bekannt:
                doppelt.add(bid)
            else:
                bekannt |= merkmale
        return doppelt

    async def _aufraeumen(self, speichern: bool = True) -> int:
        """Belege ohne Tankung löschen, die verworfen oder älter als 60 Tage sind (in Paperless bleiben sie)."""
        if not self.kern.status.get("bereit"):
            return 0
        benutzt = self._benutzt()
        doppelt = self._doppelt(benutzt)
        grenze = logik._jetzt() - datetime.timedelta(days=TANKBELEG_VORSCHLAG_TAGE)
        weg = []
        for bid, b in self.belege.items():
            if bid in benutzt or bid in self._laeufe:
                continue
            erstellt = logik._dt(b.get("erstellt"))
            if b.get("verworfen") or bid in doppelt or erstellt is None or erstellt < grenze:
                weg.append(bid)
        for bid in weg:
            b = self.belege.pop(bid)
            if bid in doppelt and not b.get("verworfen"):
                pid = tankbelege._dok_id(b.get("paperless_id"))
                if pid is not None and all(tankbelege._dok_id(x.get("paperless_id")) != pid for x in self.belege.values()):
                    self._dublette(pid, b.get("werte") or {}, str(b.get("datum") or ""), "derselbe Beleg ist schon da")
            await self.hass.async_add_executor_job(speicher.datei_loeschen, os.path.join(self._ordner(), b["datei"]))
        if weg:
            _LOGGER.debug("Tankbelege: %s nicht verwendete Belege gelöscht", len(weg))
            if speichern:
                await self._speichern()
        return len(weg)

    # ------------------------------------------------------------ Vorschläge (Belege ohne Tankung)

    def vorschlaege(self) -> list[dict[str, Any]]:
        """Belege ohne Tankung, die als Tankung vorgeschlagen werden (neueste zuerst)."""
        if not self.kern.status.get("bereit"):
            return []
        benutzt = self._benutzt()
        doppelt = self._doppelt(benutzt)
        jetzt = logik._jetzt()
        frisch = jetzt - datetime.timedelta(minutes=TANKBELEG_UPLOAD_VORSCHLAG_MIN)
        grenze = jetzt - datetime.timedelta(days=TANKBELEG_VORSCHLAG_TAGE)
        aus = []
        for bid, b in self.belege.items():
            if bid in benutzt or bid in doppelt or b.get("verworfen") or b.get("status") not in FERTIG:
                continue
            erstellt = logik._dt(b.get("erstellt"))
            if erstellt is None or erstellt < grenze:
                continue
            quelle = b.get("quelle") or "upload"
            if quelle == "upload" and erstellt > frisch:
                continue  # die Maske ist vermutlich noch offen
            st = self.stand(bid) or {}
            st.update(
                quelle=quelle,
                titel=str(b.get("name") or ""),
                datum=str((b.get("werte") or {}).get("datum") or b.get("datum") or ""),
            )
            aus.append(st)
        aus.sort(key=lambda v: (v["datum"], v["id"]), reverse=True)
        return aus

    def anzahl_neu(self) -> int:
        return len(self.vorschlaege())

    @callback
    def _melden(self) -> None:
        """Sensor auffrischen, wenn sich die Zahl der Vorschläge geändert hat (die Karte lädt dann neu)."""
        n = self.anzahl_neu()
        if n != self._neu_zuletzt:
            self._neu_zuletzt = n
            if self.kern.status.get("bereit"):
                self.kern._sensoren()

    # ------------------------------------------------------------ Dubletten (ab 1.17.0)

    def _dublette(self, pid: int, werte: dict[str, Any], datum: str, grund: str) -> None:
        """Von selbst aussortierten Beleg merken – der peBs Assistent zeigt nur eine Meldung, keine Aufgabe."""
        liste = self.suche["dubletten"]
        if any(m["pid"] == pid for m in liste) or pid in self.suche["nicht_doppelt"]:
            return
        tag = str(werte.get("datum") or datum or "")[:10]
        teile = [str(werte.get("tankstelle") or ""), f"{werte['betrag']:.2f} €".replace(".", ",") if werte.get("betrag")
                 else "", grund]
        liste.append({"pid": pid, "titel": f"Tankbeleg vom {logik._datum_de(tag)} war eine Dublette",
                      "text": " · ".join(t for t in teile if t), "gesehen": False})
        del liste[:-TANKBELEG_DUBLETTEN_MAX]

    def dubletten_meldungen(self) -> list[dict[str, Any]]:
        return [{"id": str(m["pid"]), "titel": m.get("titel") or "", "text": m.get("text") or "", "zurueck": True,
                 "paperless_id": m["pid"]} for m in reversed(self.suche["dubletten"]) if not m.get("gesehen")]

    async def dublette_antwort(self, kennung: str, aktion: str) -> dict[str, Any]:
        """„OK“ bzw. „Doch keine – zurückholen“ an einer Meldung."""
        m = next((x for x in self.suche["dubletten"] if str(x["pid"]) == kennung), None)
        if m is None:
            return {"ok": False, "fehler": "Diese Meldung gibt es nicht mehr."}
        if aktion == "ok":
            m["gesehen"] = True
            await self._speichern()
            return {"ok": True, "text": "Gesehen."}
        if aktion != "zurueck":
            return {"ok": False, "fehler": f"Unbekannte Aktion „{aktion}“."}
        self.suche["nicht_doppelt"].append(m["pid"])
        r = await self.suchen(paperless_id=m["pid"], erzwingen=True)
        if not r.get("ok") or not r.get("vorgeschlagen"):
            self.suche["nicht_doppelt"].remove(m["pid"])
            return {"ok": False, "fehler": r.get("fehler") or (r.get("ergebnis") or [{}])[0].get("aktion")
                    or "Zurückholen nicht möglich."}
        self.suche["dubletten"].remove(m)
        await self._speichern()
        return {"ok": True, "text": "Zurückgeholt – der Beleg steht als eigene Tankung unter „Zu entscheiden“."}

    def aehnliche_tankung(self, v: dict[str, Any]) -> dict[str, Any] | None:
        """Eingetragene Tankung, zu der ein Beleg ohne Tankung vielleicht gehört: höchstens ein Tag daneben und gleicher
        Betrag oder gleiche Liter – das jeweils andere weicht ab oder ist nicht lesbar. Dann fragt der Assistent."""
        if tankbelege._dok_id(v.get("paperless_id")) in self.suche["nicht_doppelt"]:
            return None
        w = v.get("werte") or {}
        betrag, liter = logik._zahl(w.get("betrag"), 0), logik._zahl(w.get("liter"), 0)
        try:
            tag = datetime.date.fromisoformat(str(w.get("datum") or v.get("datum") or "")[:10])
        except ValueError:
            return None
        for t in logik._DB.get("tankungen") or []:
            try:
                abstand = abs((datetime.date.fromisoformat(str(t.get("datum"))[:10]) - tag).days)
            except ValueError:
                continue
            # ab 1.19.0: aus einer Abbuchung nachgetragene Tankung – die Buchung kommt oft ein paar Tage später
            if t.get("geschaetzt") and betrag and abstand <= 4 and abs(logik._zahl(t.get("eur"), 0) - betrag) < 0.011:
                return t
            if abstand <= 1 and ((betrag and abs(logik._zahl(t.get("eur"), 0) - betrag) < 0.011)
                                 or (liter and abs(logik._zahl(t.get("liter"), 0) - liter) < 0.021)):
                return t
        return None

    def _geprueft(self, pid: Any) -> None:
        pid = tankbelege._dok_id(pid)
        if pid is not None and pid not in self.suche["geprueft"]:
            self.suche["geprueft"].append(pid)
            del self.suche["geprueft"][:-TANKBELEG_GEPRUEFT_MAX]

    async def verwerfen(self, ids: list[str]) -> dict[str, Any]:
        """Belege ohne Tankung verwerfen (lokal gelöscht, in Paperless bleiben sie; nicht noch einmal vorschlagen)."""
        benutzt = self._benutzt()
        jetzt = logik._jetzt().isoformat(timespec="seconds")
        weg = []
        for bid in ids:
            b = self.belege.get(str(bid))
            if b is None or str(bid) in benutzt:
                continue
            b["verworfen"] = jetzt
            self._geprueft(b.get("paperless_id"))
            weg.append(str(bid))
        if weg:
            await self._aufraeumen(speichern=False)
            await self._speichern()
            self._melden()
        return {"ok": True, "verworfen": weg}

    async def korrektur(self, d: dict[str, Any]) -> dict[str, Any]:
        """Dienst ``verbund_korrektur`` (ab 1.16.0, Vertrag in docs/verbund.md des peBs Assistenten): stand, weg (war kein
        Tankbeleg – Beleg verwerfen bzw. von der Tankung nehmen), zurueck. Eine eingetragene Tankung bleibt immer."""
        pid = tankbelege._dok_id(d.get("paperless_id"))
        aktion = str(d.get("aktion") or "stand")
        abgelehnt = self.suche.setdefault("abgelehnt", [])
        ids = [bid for bid, b in self.belege.items() if pid is not None and not b.get("verworfen")
               and tankbelege._dok_id(b.get("paperless_id")) == pid]
        if aktion == "stand":
            weg = pid is not None and pid in abgelehnt and not ids
            return {"ok": True, "name": "peBs Fahrtenbuch", "annehmen": "", "posten": [{
                "id": str(pid), "titel": "Tankbeleg", "weg": weg, "text": "kein Tankbeleg" if weg else "",
                "weg_text": "War kein Tankbeleg"}] if ids or weg else []}
        if pid is None:
            return {"ok": False, "fehler": "paperless_id fehlt."}
        if aktion == "weg":
            if not ids:
                return {"ok": False, "fehler": "Zu diesem Dokument gibt es im Fahrtenbuch keinen Beleg mehr."}
            tankungen = [t for t in logik._DB.get("tankungen") or [] if str(t.get("beleg") or "") in ids]
            for t in tankungen:
                t.pop("beleg", None)
            if pid not in abgelehnt:
                abgelehnt.append(pid)
                del abgelehnt[:-TANKBELEG_GEPRUEFT_MAX]
            await self.verwerfen(ids)
            if tankungen:
                await self.kern._nach_aenderung()
                return {"ok": True, "text": "Der Beleg hängt nicht mehr an der Tankung. Die Tankung selbst bleibt – löschen "
                                            "kannst du sie im Fahrtenbuch."}
            return {"ok": True, "text": "Nicht mehr als Tankung vorgeschlagen."}
        if aktion == "zurueck":
            r = await self.suchen(paperless_id=pid, erzwingen=True)
            if not r.get("ok"):
                return r
            if pid in abgelehnt:
                abgelehnt.remove(pid)
                await self._speichern()
            return {"ok": True, "text": f"Tankbeleg: {(r.get('ergebnis') or [{}])[0].get('aktion') or 'wieder angesehen'}."}
        return {"ok": False, "fehler": f"Unbekannte Aktion „{aktion}“."}

    async def aufraeumen(self) -> None:
        if await self._aufraeumen():
            self._melden()

    async def abgenommen(self, bid: str | None) -> None:
        """Beleg wurde von seiner Tankung genommen (ersetzt, entfernt, Tankung gelöscht): verwerfen."""
        if bid:
            await self.verwerfen([bid])

    # ------------------------------------------------------------ Neue Tankbelege in Paperless finden

    async def suchen(
        self, probelauf: bool = False, tage: int | None = None, paperless_id: int | None = None, erzwingen: bool = False
    ) -> dict[str, Any]:
        """Neue Dokumente in Paperless lesen: an passende Tankung hängen oder als Tankung vorschlagen.

        paperless_id: nur dieses Dokument ansehen (z. B. vom peBs Assistent); erzwingen: auch übernehmen, wenn es
        schon geprüft ist oder Liter und Preis nicht sicher lesbar sind – der Nutzer bzw. die Auswertung sagt, dass es
        ein Tankbeleg ist; die Werte trägt er dann selbst ein."""
        z = self.paperless()
        if z is None:
            return {"ok": False, "fehler": "Die Integration Paperless-ngx ist nicht eingerichtet."}
        if not self.kern.status.get("bereit"):
            return {"ok": False, "fehler": "Das Fahrtenbuch startet noch."}
        async with self._such_sperre:
            jetzt = logik._jetzt()
            if tage is None:
                tage = TANKBELEG_SUCHE_TAGE if self.suche.get("seit") else TANKBELEG_SUCHE_TAGE_ERST
            sitzung = async_get_clientsession(self.hass, verify_ssl=z["ssl"])
            kopf = {"Authorization": f"Token {z['token']}", "Accept": "application/json"}
            try:
                if paperless_id is not None:
                    dokumente = [await self._dokument(z, sitzung, kopf, paperless_id)]
                else:
                    dokumente = await self._dokumente_seit(z, sitzung, kopf, jetzt - datetime.timedelta(days=tage))
            except PaperlessFehler as err:
                return {"ok": False, "fehler": str(err)}
            geprueft = set(self.suche["geprueft"])
            bekannt = {tankbelege._dok_id(b.get("paperless_id")) for b in self.belege.values()}
            ergebnis = []
            neu = angehaengt = 0
            for d in dokumente:
                pid = tankbelege._dok_id(d.get("id"))
                if pid is None:
                    continue
                titel = str(d.get("title") or "")
                eintrag: dict[str, Any] = {"id": pid, "titel": titel}
                ergebnis.append(eintrag)
                if pid in bekannt:
                    eintrag["aktion"] = "schon im Fahrtenbuch"
                    continue
                if pid in geprueft and not erzwingen:
                    eintrag["aktion"] = "schon geprüft"
                    continue
                if titel.startswith(EIGENER_TITEL) and not erzwingen:
                    eintrag["aktion"] = "selbst hochgeladen"
                    if not probelauf:
                        self._geprueft(pid)
                    continue
                werte = tankbelege.werte_lesen(str(d.get("content") or ""), jetzt.date())
                eintrag["werte"] = werte
                if not werte.get("sicher") and not erzwingen:
                    eintrag["aktion"] = "kein Tankbeleg"
                    if not probelauf:
                        self._geprueft(pid)
                    continue
                datum = str(werte.get("datum") or str(d.get("created") or "")[:10] or jetzt.date().isoformat())
                t = None if pid in self.suche["nicht_doppelt"] else self._passende_tankung(datum, werte)
                if t is not None and t.get("beleg"):
                    eintrag["aktion"] = f"Tankung vom {logik._datum_de(t.get('datum'))} hat schon einen Beleg"
                    if not probelauf:
                        if not _zu_alt(datum, jetzt.date()):
                            self._dublette(pid, werte, datum, "die Tankung hat schon einen Beleg")
                        self._geprueft(pid)
                    continue
                if t is None and _zu_alt(datum, jetzt.date()):
                    # alter Beleg ohne passende Tankung (z. B. aus dem Altbestand): keine neue Tankung vorschlagen
                    eintrag["aktion"] = (
                        f"älter als {TANKBELEG_ALTER_TAGE} Tage ({logik._datum_de(datum)}) – nicht als Tankung vorgeschlagen"
                    )
                    if not probelauf:
                        self._geprueft(pid)
                    continue
                if probelauf:
                    eintrag["aktion"] = (
                        f"an die Tankung vom {logik._datum_de(t.get('datum'))} hängen" if t else "als Tankung vorschlagen"
                    )
                    continue
                bid = await self._beleg_aus_paperless(z, sitzung, kopf, pid, titel, datum, werte)
                if bid is None:
                    eintrag["aktion"] = "Download gescheitert – nächstes Mal wieder"
                    continue
                self._geprueft(pid)
                if t is not None:
                    t["beleg"] = bid
                    angehaengt += 1
                    eintrag["aktion"] = f"an die Tankung vom {logik._datum_de(t.get('datum'))} gehängt"
                else:
                    neu += 1
                    eintrag["aktion"] = "als Tankung vorgeschlagen"
            if not probelauf:
                if paperless_id is None:  # ein einzelnes Dokument verschiebt den Suchstand nicht
                    self.suche["seit"] = jetzt.isoformat(timespec="seconds")
                await self._speichern()
                if angehaengt:
                    await self.kern._nach_aenderung()
                self._melden()
        if neu or angehaengt:
            _LOGGER.info("Tankbelege aus Paperless: %s vorgeschlagen, %s angehängt", neu, angehaengt)
        return {
            "ok": True,
            "probelauf": probelauf,
            "tage": tage,
            "dokumente": len(dokumente),
            "vorgeschlagen": neu,
            "angehaengt": angehaengt,
            "ergebnis": ergebnis,
        }

    async def _dokumente_seit(
        self, z: dict[str, Any], sitzung: Any, kopf: dict[str, str], ab: datetime.datetime
    ) -> list[dict[str, Any]]:
        """Dokumente, die seit ``ab`` in Paperless hinzugekommen sind (älteste zuerst)."""
        alle: list[dict[str, Any]] = []
        for seite in range(1, SEITEN_MAX + 1):
            params = {
                "added__gt": ab.isoformat(timespec="seconds"),
                "ordering": "added",
                "page_size": "25",
                "page": str(seite),
                "fields": "id,title,created,added,content",
            }
            try:
                async with sitzung.get(
                    z["url"] + PL_DOKUMENTE, params=params, headers=kopf, timeout=aiohttp.ClientTimeout(total=60)
                ) as r:
                    if r.status == 404 and seite > 1:
                        break  # keine weitere Seite
                    if r.status >= 400:
                        raise PaperlessFehler(tankbelege.http_fehler(r.status, await r.text()))
                    antwort = await r.json(content_type=None)
            except (aiohttp.ClientError, TimeoutError, ValueError) as err:
                raise PaperlessFehler(f"Paperless nicht erreichbar ({str(err)[:100]}).") from err
            liste = antwort.get("results") if isinstance(antwort, dict) else antwort
            liste = [d for d in liste or [] if isinstance(d, dict)] if isinstance(liste, list) else []
            alle.extend(liste)
            if len(liste) < 25 or not (isinstance(antwort, dict) and antwort.get("next")):
                break
        return alle

    async def _dokument(self, z: dict[str, Any], sitzung: Any, kopf: dict[str, str], pid: int) -> dict[str, Any]:
        """Ein Dokument aus Paperless (mit Text)."""
        try:
            async with sitzung.get(
                f"{z['url']}{PL_DOKUMENTE}{int(pid)}/", params={}, headers=kopf, timeout=aiohttp.ClientTimeout(total=60)
            ) as r:
                if r.status == 404:
                    raise PaperlessFehler(f"Das Dokument {int(pid)} gibt es in Paperless nicht (mehr).")
                if r.status >= 400:
                    raise PaperlessFehler(tankbelege.http_fehler(r.status, await r.text()))
                antwort = await r.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise PaperlessFehler(f"Paperless nicht erreichbar ({str(err)[:100]}).") from err
        if not isinstance(antwort, dict) or tankbelege._dok_id(antwort.get("id")) is None:
            raise PaperlessFehler(f"Paperless hat zum Dokument {int(pid)} keine Daten geliefert.")
        return antwort

    def _passende_tankung(self, datum: str, werte: dict[str, Any]) -> dict[str, Any] | None:
        """Tankung am selben Tag (±1) mit denselben Litern oder None."""
        liter = werte.get("liter")
        try:
            tag = datetime.date.fromisoformat(str(datum)[:10])
        except ValueError:
            return None
        if not liter:
            return None
        beste: tuple[int, dict[str, Any]] | None = None
        for t in logik._DB.get("tankungen") or []:
            try:
                abstand = abs((datetime.date.fromisoformat(str(t.get("datum"))[:10]) - tag).days)
            except ValueError:
                continue
            if abstand > 1 or abs(logik._zahl(t.get("liter"), 0) - float(liter)) > 0.021:
                continue
            if beste is None or abstand < beste[0]:
                beste = (abstand, t)
        return beste[1] if beste else None

    async def _beleg_aus_paperless(
        self,
        z: dict[str, Any],
        sitzung: Any,
        kopf: dict[str, str],
        pid: int,
        titel: str,
        datum: str,
        werte: dict[str, Any],
    ) -> str | None:
        """Dokument aus Paperless holen und als Beleg ablegen (Kennung oder None)."""
        try:
            async with sitzung.get(
                f"{z['url']}{PL_DOKUMENTE}{pid}/download/",
                params={},
                headers={"Authorization": kopf["Authorization"]},
                timeout=aiohttp.ClientTimeout(total=60),
            ) as r:
                if r.status >= 400:
                    _LOGGER.debug("Tankbeleg aus Paperless %s: HTTP %s", pid, r.status)
                    return None
                inhalt = await r.read()
                typ = str(r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("Tankbeleg aus Paperless %s: %s", pid, err)
            return None
        if typ not in tankbelege.TYPEN:
            typ = tankbelege.typ_aus_inhalt(inhalt) or ""
        if not inhalt or typ not in tankbelege.TYPEN or len(inhalt) > TANKBELEG_MAX_BYTES:
            return None
        jetzt = logik._jetzt()
        bid = "b" + jetzt.strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(3)
        dateiname = f"{bid}.{tankbelege.TYPEN[typ]}"
        await self.hass.async_add_executor_job(speicher.datei_schreiben, os.path.join(self._ordner(), dateiname), inhalt)
        self.belege[bid] = {
            "datei": dateiname,
            "typ": typ,
            "groesse": len(inhalt),
            "name": titel[:120],
            "datum": datum,
            "erstellt": jetzt.isoformat(timespec="seconds"),
            "status": "fertig",
            "quelle": "paperless",
            "paperless_id": pid,
            "werte": werte,
        }
        return bid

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
        if name == "tankbelege_suchen":
            tage = daten.get("tage")
            pid = tankbelege._dok_id(daten.get("paperless_id")) if daten.get("paperless_id") not in (None, "") else None
            if daten.get("paperless_id") not in (None, "") and pid is None:
                return {"ok": False, "fehler": "paperless_id muss die Nummer eines Paperless-Dokuments sein."}
            return await self.suchen(
                probelauf=logik._ja(daten.get("probelauf", False)),
                tage=max(1, min(60, int(logik._zahl(tage, 3)))) if tage not in (None, "") else None,
                paperless_id=pid,
                erzwingen=logik._ja(daten.get("erzwingen", False)),
            )
        if name == "tankbelege_verwerfen":
            roh = daten.get("id")
            ids = roh if isinstance(roh, (list, tuple)) else str(roh or "").split(",")
            return await self.verwerfen([str(x).strip() for x in ids if str(x).strip()])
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


def _zu_alt(datum: str, heute: datetime.date) -> bool:
    """Liegt das Datum des Belegs mehr als TANKBELEG_ALTER_TAGE zurück? (Unlesbares Datum: nein.)"""
    try:
        tag = datetime.date.fromisoformat(str(datum)[:10])
    except ValueError:
        return False
    return (heute - tag).days > TANKBELEG_ALTER_TAGE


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
