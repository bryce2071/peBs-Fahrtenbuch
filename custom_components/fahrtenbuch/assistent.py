"""Entscheidungen für den peBs Assistent (und die eigene Karte): Tankbelege ohne Tankung und Tankzahlungen laut
Konto ohne Eintrag.

- ``fahrtenbuch.assistent_offen`` – was offen ist, je Gruppe mit Einträgen, Eingabefeldern und Aktionen
  (``nur_anzahl``: nur die Zahlen, ``mit_verworfen``: auch verworfene Tankzahlungen zum Wiederherstellen).
- ``fahrtenbuch.assistent_entscheiden`` – ``gruppe``, ``id``, ``aktion`` (eintragen, verwerfen, wiederherstellen),
  ``werte`` (km, liter, betrag, datum, voll) und ``trotzdem`` (Rückfrage zum km-Stand bestätigt).

Der Assistent zeigt die Gruppen an einer Stelle mit allen anderen Aufgaben; Aufbau der Antwort siehe README
(„Entscheidungen im peBs Assistent“). Kontodaten speichert das Fahrtenbuch nicht – nur, welche Abbuchungen
verworfen wurden (Kennung und Prüfsumme), in ``kontoabgleich.json``.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import time
from typing import Any

from homeassistant.core import HomeAssistant

from . import konto, logik, speicher
from .const import (
    KONTO_CACHE_S,
    KONTO_DATEI,
    KONTO_DIENST,
    KONTO_DOMAIN,
    KONTO_KATEGORIEN,
    KONTO_TAGE,
    KONTO_VERWORFEN_TAGE,
    ORDNER,
    TANKBELEG_URL,
)

_LOGGER = logging.getLogger(__name__)

GRUPPE_BELEGE = "tankbelege"
GRUPPE_ZAHLUNGEN = "tankzahlungen"


def _eur(x: Any) -> str:
    return f"{float(x):,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def _z(x: Any, n: int) -> str:
    return f"{float(x):.{n}f}".replace(".", ",")


class Entscheidungen:
    """Offene Tankbelege und Tankzahlungen für den peBs Assistent – lesen und entscheiden."""

    def __init__(self, kern: Any) -> None:
        self.kern = kern
        self.hass: HomeAssistant = kern.hass
        self.verworfen: list[dict[str, Any]] = []
        self._bank: dict[str, Any] | None = None  # {"zeit": monotonic, "buchungen": [...]} – nur im Speicher
        self.konto_fehler = ""
        self._bank_sperre = asyncio.Lock()
        self._schreiben = asyncio.Lock()

    # ------------------------------------------------------------ Speicher

    def _datei(self) -> str:
        return self.hass.config.path(ORDNER, KONTO_DATEI)

    async def async_start(self) -> None:
        daten = await self.hass.async_add_executor_job(speicher.json_lesen, self._datei())
        roh = daten.get("verworfen") if isinstance(daten.get("verworfen"), list) else []
        self.verworfen = [
            {"id": str(v.get("id") or ""), "schluessel": str(v.get("schluessel") or ""), "zeit": str(v.get("zeit") or "")}
            for v in roh
            if isinstance(v, dict) and (v.get("id") or v.get("schluessel"))
        ]

    async def _speichern(self) -> None:
        grenze = (logik._jetzt() - datetime.timedelta(days=KONTO_VERWORFEN_TAGE)).isoformat(timespec="seconds")
        self.verworfen = [v for v in self.verworfen if not v.get("zeit") or v["zeit"] >= grenze]
        async with self._schreiben:
            text = json.dumps({"version": 1, "verworfen": self.verworfen}, ensure_ascii=False, indent=1)
            await self.hass.async_add_executor_job(speicher.daten_schreiben_einfach, self._datei(), text)

    # ------------------------------------------------------------ Kontodaten (peBs Kontoauszüge)

    def konto_da(self) -> bool:
        return self.hass.services.has_service(KONTO_DOMAIN, KONTO_DIENST)

    async def buchungen(self, frisch: bool = False) -> list[dict[str, Any]] | None:
        """Tankzahlungen der letzten 60 Tage (5 Minuten im Speicher) oder None ohne peBs Kontoauszüge."""
        if not self.konto_da():
            return None
        async with self._bank_sperre:
            if not frisch and self._bank and time.monotonic() - self._bank["zeit"] < KONTO_CACHE_S:
                return self._bank["buchungen"]
            von = (logik._jetzt().date() - datetime.timedelta(days=KONTO_TAGE)).isoformat()
            gesehen: dict[str, dict[str, Any]] = {}
            for kategorie in KONTO_KATEGORIEN:
                daten = {"kategorie": kategorie, "von": von, "richtung": "aus", "min": konto.MIN_BETRAG,
                         "pro_seite": 500, "umbuchungen": False}
                try:
                    async with asyncio.timeout(60):
                        erg = await self.hass.services.async_call(KONTO_DOMAIN, KONTO_DIENST, daten, blocking=True,
                                                                  return_response=True)
                except Exception as err:  # noqa: BLE001 – ohne Kontodaten bleibt die Liste leer bzw. alt
                    _LOGGER.debug("Fahrtenbuch: Tankzahlungen aus peBs Kontoauszüge nicht lesbar: %s", err)
                    self.konto_fehler = f"peBs Kontoauszüge antwortet gerade nicht ({str(err)[:120] or type(err).__name__})."
                    return self._bank["buchungen"] if self._bank else []
                liste = erg.get("buchungen") if isinstance(erg, dict) else None
                for b in liste if isinstance(liste, list) else []:
                    if isinstance(b, dict) and b.get("id"):
                        gesehen[str(b["id"])] = b
            self.konto_fehler = ""
            self._bank = {"zeit": time.monotonic(), "buchungen": list(gesehen.values())}
            return self._bank["buchungen"]

    # ------------------------------------------------------------ Was ist offen?

    async def _lage(self) -> dict[str, Any]:
        tb = self.kern.tankbelege
        belege = tb.vorschlaege() if tb is not None else []
        buchungen = await self.buchungen()
        z = konto.zuordnen(buchungen or [], logik._DB.get("tankungen") or [], belege, self.verworfen)
        return {"belege": belege, "buchungen": buchungen, **z}

    async def offen(self, nur_anzahl: bool = False, mit_verworfen: bool = False) -> dict[str, Any]:
        if not self.kern.status.get("bereit"):
            return {"ok": False, "fehler": "Das Fahrtenbuch startet noch."}
        lage = await self._lage()
        tb = self.kern.tankbelege
        paperless = tb is not None and tb.paperless() is not None
        anzahl = {GRUPPE_BELEGE: len(lage["belege"]), GRUPPE_ZAHLUNGEN: len(lage["offen"])}
        aus: dict[str, Any] = {
            "ok": True,
            "name": "Fahrtenbuch",
            "auto": self.kern.name_v,
            "konto": lage["buchungen"] is not None,
            "paperless": paperless,
            "anzahl": anzahl,
            "verworfen_anzahl": len(lage["verworfen"]),
        }
        if nur_anzahl:
            return aus
        letzt = konto.letzter_km(logik._DB.get("tankungen") or [])
        gruppen = []
        if paperless or lage["belege"]:
            gruppen.append({
                "key": GRUPPE_BELEGE,
                "titel": "Tankbelege ohne Tankung",
                "kurz": "Tankbelege",
                "icon": "mdi:receipt-text-plus-outline",
                "text": (f"Belege aus Paperless – hochgeladen oder als E-Beleg gekommen –, zu denen im Fahrtenbuch "
                         f"noch keine Tankung für den {self.kern.name_v} steht. Eintragen braucht meist nur noch den "
                         f"km-Stand. „Verwerfen“, wenn es kein Tankbeleg für den {self.kern.name_v} ist – in "
                         f"Paperless bleibt er."),
                "leer": "Kein Tankbeleg wartet aufs Eintragen.",
                "eintraege": [self._beleg_eintrag(v, lage["zu_belegen"].get(str(v["id"])), letzt)
                              for v in lage["belege"]],
            })
        if lage["buchungen"] is not None:
            gruppe: dict[str, Any] = {
                "key": GRUPPE_ZAHLUNGEN,
                "titel": "Tankzahlungen laut Konto ohne Eintrag",
                "kurz": "Tankzahlungen",
                "icon": "mdi:bank-outline",
                "text": (f"Abbuchungen der letzten {KONTO_TAGE} Tage aus peBs Kontoauszüge (Kategorie Tanken), zu "
                         f"denen im Fahrtenbuch keine Tankung passt (gleicher Betrag, höchstens "
                         f"{konto.TAGE_TOLERANZ} Tage daneben). Je Zahlung: als Tankung für den "
                         f"{self.kern.name_v} eintragen – dafür Liter und km-Stand – oder „Kein Tankbeleg“, z. B. Waschanlage, Shop "
                         f"oder ein anderes Auto. Verworfenes lässt sich wiederherstellen."),
                "leer": f"Alle Tankzahlungen der letzten {KONTO_TAGE} Tage sind eingetragen oder verworfen.",
                "eintraege": [self._zahlung_eintrag(b, letzt) for b in lage["offen"]],
            }
            if self.konto_fehler:
                gruppe["fehler"] = self.konto_fehler
            if mit_verworfen:
                gruppe["verworfen"] = [self._zahlung_eintrag(b, letzt, verworfen=True) for b in lage["verworfen"]]
            gruppen.append(gruppe)
        aus["gruppen"] = gruppen
        return aus

    @staticmethod
    def _km_feld(letzt: tuple[int, str] | None) -> dict[str, Any]:
        feld: dict[str, Any] = {"key": "km", "name": "km-Stand", "typ": "zahl", "pflicht": True, "einheit": "km",
                                "schritt": 1, "min": 1, "max": 999999}
        if letzt:
            feld["hinweis"] = f"zuletzt {logik._tsd(letzt[0])} km am {logik._datum_de(letzt[1])}"
        return feld

    @staticmethod
    def _felder(km: dict[str, Any], liter: Any, betrag: Any, datum: str) -> list[dict[str, Any]]:
        return [
            km,
            {"key": "liter", "name": "Liter", "typ": "zahl", "pflicht": True, "einheit": "l", "schritt": 0.01,
             "min": 0.01, "max": 200, "wert": liter},
            {"key": "betrag", "name": "Betrag", "typ": "zahl", "einheit": "€", "schritt": 0.01, "min": 0, "max": 500,
             "wert": betrag},
            {"key": "datum", "name": "Datum", "typ": "datum", "wert": datum},
            {"key": "voll", "name": "Vollgetankt", "typ": "ja_nein", "wert": True},
        ]

    def _beleg_eintrag(self, v: dict[str, Any], zahlung: dict[str, Any] | None,
                       letzt: tuple[int, str] | None) -> dict[str, Any]:
        w = v.get("werte") or {}
        werte = []
        if konto.zahl(w.get("liter")):
            werte.append(f"{_z(w['liter'], 2)} l")
        if konto.zahl(w.get("preis_l")):
            werte.append(f"{_z(w['preis_l'], 3)} €/l")
        unter = " · ".join(werte) or "Werte nicht lesbar – beim Eintragen selbst ergänzen"
        betrag = konto.zahl(w.get("betrag"))
        if betrag is None and zahlung is not None:
            betrag = konto.betrag_von(zahlung)
        hinweis = ""
        if zahlung is not None:
            hinweis = (f"Passt zur Abbuchung vom {logik._datum_de(zahlung.get('datum'))}"
                       f"{' (' + str(zahlung.get('konto')) + ')' if zahlung.get('konto') else ''}.")
        elif v.get("quelle") != "paperless":
            hinweis = "Im Fahrtenbuch hochgeladen, Tankung noch nicht gespeichert."
        return {
            "id": str(v["id"]),
            "datum": str(v.get("datum") or ""),
            "titel": str(w.get("tankstelle") or "Tankbeleg"),
            "unter": unter,
            "betrag": betrag,
            "hinweis": hinweis,
            "paperless_id": v.get("paperless_id"),
            # Datei zum Ansehen (angemeldet, signieren), Vorschaubild nur bei Fotos
            "datei": f"{TANKBELEG_URL}/{v['id']}",
            "bild": f"{TANKBELEG_URL}/{v['id']}" if str(v.get("typ") or "").startswith("image/") else "",
            "felder": self._felder(self._km_feld(letzt), konto.zahl(w.get("liter")), betrag, str(v.get("datum") or "")),
            "aktionen": [
                {"key": "eintragen", "name": "Als Tankung eintragen", "icon": "mdi:gas-station", "formular": True,
                 "haupt": True},
                {"key": "verwerfen", "name": "Verwerfen", "icon": "mdi:close-circle-outline",
                 "frage": "Beleg verwerfen? In Paperless bleibt er, im Fahrtenbuch wird er nicht mehr vorgeschlagen."},
            ],
        }

    def _zahlung_eintrag(self, b: dict[str, Any], letzt: tuple[int, str] | None,
                         verworfen: bool = False) -> dict[str, Any]:
        eintrag: dict[str, Any] = {
            "id": str(b["id"]),
            "datum": str(b.get("datum") or "")[:10],
            "titel": str(b.get("gegenpartei") or "Tankstelle"),
            "unter": str(b.get("konto") or ""),
            "betrag": konto.betrag_von(b),
        }
        if verworfen:
            eintrag["aktionen"] = [{"key": "wiederherstellen", "name": "Wiederherstellen", "icon": "mdi:undo"}]
            return eintrag
        eintrag["felder"] = self._felder(self._km_feld(letzt), None, konto.betrag_von(b), eintrag["datum"])
        eintrag["aktionen"] = [
            {"key": "eintragen", "name": "Als Tankung eintragen", "icon": "mdi:gas-station", "formular": True,
             "haupt": True},
            {"key": "verwerfen", "name": "Kein Tankbeleg", "icon": "mdi:close-circle-outline"},
            {"key": "hochladen", "name": "Beleg hochladen", "icon": "mdi:camera-outline", "art": "hochladen"},
        ]
        return eintrag

    # ------------------------------------------------------------ Entscheiden

    async def entscheiden(self, d: dict[str, Any]) -> dict[str, Any]:
        if not self.kern.status.get("bereit"):
            return {"ok": False, "fehler": "Das Fahrtenbuch startet noch – bitte gleich noch einmal."}
        gruppe = str(d.get("gruppe") or "").strip()
        eid = str(d.get("id") or "").strip()
        aktion = str(d.get("aktion") or "").strip()
        werte = d.get("werte") if isinstance(d.get("werte"), dict) else {}
        trotzdem = logik._ja(d.get("trotzdem", False))
        if not eid:
            return {"ok": False, "fehler": "Welcher Eintrag? (id fehlt)"}
        if gruppe == GRUPPE_BELEGE:
            return await self._beleg(eid, aktion, werte, trotzdem)
        if gruppe == GRUPPE_ZAHLUNGEN:
            return await self._zahlung(eid, aktion, werte, trotzdem)
        return {"ok": False, "fehler": f"Unbekannte Gruppe „{gruppe}“."}

    async def _beleg(self, bid: str, aktion: str, werte: dict[str, Any], trotzdem: bool) -> dict[str, Any]:
        tb = self.kern.tankbelege
        lage = await self._lage()
        v = next((x for x in lage["belege"] if str(x.get("id")) == bid), None)
        if tb is None or v is None:
            return {"ok": False, "fehler": "Den Beleg gibt es nicht mehr – vielleicht schon eingetragen oder verworfen."}
        zahlung = lage["zu_belegen"].get(bid)
        if aktion == "verwerfen":
            await tb.verwerfen([bid])
            if zahlung is not None and not konto.verworfen_finden(zahlung, self.verworfen):
                self._merken(zahlung)  # dieselbe Tankung laut Konto nicht noch einmal anbieten
                await self._speichern()
            return {"ok": True, "text": "Beleg verworfen – in Paperless bleibt er."
                                        + (" Die passende Abbuchung ist mit verworfen." if zahlung else "")}
        if aktion != "eintragen":
            return {"ok": False, "fehler": f"Unbekannte Aktion „{aktion}“."}
        w = v.get("werte") or {}
        liter = self._wert(werte, "liter", w.get("liter"))
        betrag = self._wert(werte, "betrag", w.get("betrag") if w.get("betrag") is not None else (
            konto.betrag_von(zahlung) if zahlung else None))
        daten: dict[str, Any] = {
            "datum": str(werte.get("datum") or v.get("datum") or "")[:10],
            "km": werte.get("km"),
            "liter": liter,
            "betrag": betrag,
            "voll": werte.get("voll", True),
            "notiz": str(w.get("tankstelle") or ""),
            "beleg": bid,
            "trotzdem": trotzdem,
        }
        # €/l vom Beleg, solange Liter und Betrag dem Beleg entsprechen (Rabatt!) – sonst rechnet das Fahrtenbuch
        if konto.zahl(w.get("preis_l")) and self._gleich(liter, w.get("liter")) and self._gleich(betrag, w.get("betrag")):
            daten["preis_l"] = w["preis_l"]
        return await self._tanken(daten)

    async def _zahlung(self, zid: str, aktion: str, werte: dict[str, Any], trotzdem: bool) -> dict[str, Any]:
        lage = await self._lage()
        b = next((x for x in (lage["buchungen"] or []) if str(x.get("id")) == zid), None)
        if aktion == "wiederherstellen":
            vorher = len(self.verworfen)
            schluessel = konto.schluessel(b) if b is not None else None
            self.verworfen = [v for v in self.verworfen if v.get("id") != zid and (
                schluessel is None or v.get("schluessel") != schluessel)]
            if len(self.verworfen) == vorher:
                return {"ok": False, "fehler": "Diese Zahlung war nicht verworfen."}
            await self._speichern()
            return {"ok": True, "text": "Wiederhergestellt – die Zahlung steht wieder zum Entscheiden da."}
        if b is None:
            return {"ok": False, "fehler": f"Die Abbuchung steht nicht mehr in den letzten {KONTO_TAGE} Tagen von peBs "
                                          f"Kontoauszüge."}
        if aktion == "verwerfen":
            if not konto.verworfen_finden(b, self.verworfen):
                self._merken(b)
                await self._speichern()
            return {"ok": True, "text": f"Verworfen: {b.get('gegenpartei') or 'Zahlung'} vom "
                                        f"{logik._datum_de(b.get('datum'))} ({_eur(konto.betrag_von(b))}) ist kein "
                                        f"Tankbeleg für den {self.kern.name_v}."}
        if aktion != "eintragen":
            return {"ok": False, "fehler": f"Unbekannte Aktion „{aktion}“."}
        daten = {
            "datum": str(werte.get("datum") or b.get("datum") or "")[:10],
            "km": werte.get("km"),
            "liter": werte.get("liter"),
            "betrag": self._wert(werte, "betrag", konto.betrag_von(b)),
            "voll": werte.get("voll", True),
            "notiz": str(b.get("gegenpartei") or ""),
            "trotzdem": trotzdem,
        }
        return await self._tanken(daten)

    def _merken(self, b: dict[str, Any]) -> None:
        self.verworfen.append({"id": str(b.get("id") or ""), "schluessel": konto.schluessel(b),
                               "zeit": logik._jetzt().isoformat(timespec="seconds")})

    @staticmethod
    def _wert(werte: dict[str, Any], key: str, standard: Any) -> Any:
        x = werte.get(key)
        return standard if x in (None, "") else x

    @staticmethod
    def _gleich(a: Any, b: Any) -> bool:
        x, y = konto.zahl(a), konto.zahl(b)
        return x is not None and y is not None and abs(x - y) < 0.005

    async def _tanken(self, daten: dict[str, Any]) -> dict[str, Any]:
        erg = await self.kern.async_dienst("tanken", daten)
        if not erg.get("ok"):
            return {"ok": False, "fehler": erg.get("fehler") or "Nicht gespeichert.", "frage": bool(erg.get("frage"))}
        t = erg.get("tankung") or {}
        teile = [f"{_z(t['liter'], 2)} l" if konto.zahl(t.get("liter")) else "",
                 _eur(t["eur"]) if konto.zahl(t.get("eur")) is not None else "",
                 f"km-Stand {logik._tsd(t['km_stand'])}" if konto.zahl(t.get("km_stand")) else ""]
        return {"ok": True, "id": erg.get("id"),
                "text": f"Tankung vom {logik._datum_de(t.get('datum') or daten.get('datum'))} gespeichert – "
                        f"{', '.join(x for x in teile if x)}."}

    # ------------------------------------------------------------ Dienste

    async def async_dienst(self, name: str, daten: dict[str, Any]) -> dict[str, Any]:
        if name == "assistent_offen":
            return await self.offen(nur_anzahl=logik._ja(daten.get("nur_anzahl", False)),
                                    mit_verworfen=logik._ja(daten.get("mit_verworfen", False)))
        if name == "assistent_entscheiden":
            return await self.entscheiden(daten)
        return {"ok": False, "fehler": "Unbekannter Dienst: " + name}
