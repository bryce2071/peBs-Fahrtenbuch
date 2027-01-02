"""Entscheidungen für den peBs Assistent (und die eigene Karte): Tankbelege ohne Tankung und Tankzahlungen laut
Konto ohne Eintrag.

- ``fahrtenbuch.assistent_offen`` – was offen ist, je Gruppe mit Einträgen, Eingabefeldern und Aktionen
  (``nur_anzahl``: nur die Zahlen, ``mit_verworfen``: auch verworfene Tankzahlungen zum Wiederherstellen).
- ``fahrtenbuch.assistent_entscheiden`` – ``gruppe``, ``id``, ``aktion`` (eintragen, verwerfen, wiederherstellen,
  regel, regel_nein, regel_loeschen), ``werte`` (km, liter, betrag, datum, voll; bei regel: wer, bis) und
  ``trotzdem`` (Rückfrage zum km-Stand bestätigt).
- Regeln: Zahlungen an einen Empfänger bis zu einem Betrag gelten als „kein Tankbeleg“ (Waschanlage, Shop …).
  Sind mehrere kleine Zahlungen an denselben Empfänger offen, steht ein Vorschlag (Eintrag mit ``art: vorschlag``)
  oben in der Gruppe tankzahlungen; Regeln selbst stehen unter „Verworfen“ zum Löschen.

Der Assistent zeigt die Gruppen an einer Stelle mit allen anderen Aufgaben; Aufbau der Antwort siehe README
(„Entscheidungen im peBs Assistent“). Kontodaten speichert das Fahrtenbuch nicht – nur, welche Abbuchungen
verworfen wurden (Kennung und Prüfsumme), dazu die Regeln, in ``kontoabgleich.json``.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import secrets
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
GRUPPE_LUECKEN = "luecken"  # ab 1.19.0: Zeiträume, in denen vermutlich ein Tankbeleg fehlt
REGEL_VORSCHLAG = "regel:"  # Kennung eines Vorschlags: regel:<Empfänger normiert>
REGEL_IST = "regel-ist:"  # Kennung einer angelegten Regel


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
        self.regeln: list[dict[str, Any]] = []  # {"id", "wer" (wie eingegeben), "bis", "zeit"}
        self.ausnahmen: list[dict[str, Any]] = []  # trotz Regel wiederhergestellt: {"id", "schluessel", "zeit"}
        self.abgelehnt: list[str] = []  # Empfänger, für die keine Regel vorgeschlagen werden soll (normiert)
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
        self.verworfen = self._kennungen(roh)
        self.ausnahmen = self._kennungen(daten.get("ausnahmen"))
        self.regeln = [
            {"id": str(r.get("id")), "wer": str(r.get("wer") or "")[:60], "bis": float(konto.zahl(r.get("bis")) or 0),
             "zeit": str(r.get("zeit") or "")}
            for r in (daten.get("regeln") if isinstance(daten.get("regeln"), list) else [])
            if isinstance(r, dict) and r.get("id") and konto.norm(r.get("wer")) and (konto.zahl(r.get("bis")) or 0) > 0
        ]
        self.abgelehnt = [str(x) for x in (daten.get("abgelehnt") if isinstance(daten.get("abgelehnt"), list) else [])
                          if str(x).strip()][:200]

    @staticmethod
    def _kennungen(roh: Any) -> list[dict[str, str]]:
        return [
            {"id": str(v.get("id") or ""), "schluessel": str(v.get("schluessel") or ""), "zeit": str(v.get("zeit") or "")}
            for v in (roh if isinstance(roh, list) else [])
            if isinstance(v, dict) and (v.get("id") or v.get("schluessel"))
        ]

    async def _speichern(self) -> None:
        grenze = (logik._jetzt() - datetime.timedelta(days=KONTO_VERWORFEN_TAGE)).isoformat(timespec="seconds")
        self.verworfen = [v for v in self.verworfen if not v.get("zeit") or v["zeit"] >= grenze]
        self.ausnahmen = [v for v in self.ausnahmen if not v.get("zeit") or v["zeit"] >= grenze]
        async with self._schreiben:
            text = json.dumps({"version": 1, "verworfen": self.verworfen, "regeln": self.regeln,
                               "ausnahmen": self.ausnahmen, "abgelehnt": self.abgelehnt}, ensure_ascii=False, indent=1)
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
        z = konto.zuordnen(buchungen or [], logik._DB.get("tankungen") or [], belege, self.verworfen, self.regeln,
                           self.ausnahmen)
        z["vorschlaege"] = konto.regel_vorschlaege(z["offen"], self.regeln, self.abgelehnt)
        return {"belege": belege, "buchungen": buchungen, **z}

    async def offen(self, nur_anzahl: bool = False, mit_verworfen: bool = False) -> dict[str, Any]:
        if not self.kern.status.get("bereit"):
            return {"ok": False, "fehler": "Das Fahrtenbuch startet noch."}
        lage = await self._lage()
        tb = self.kern.tankbelege
        paperless = tb is not None and tb.paperless() is not None
        tankungen = self._ausgewertet()
        luecken = [t for t in reversed(tankungen) if (t.get("luecke") or {}).get("status") == "offen"]
        anzahl = {GRUPPE_BELEGE: len(lage["belege"]), GRUPPE_ZAHLUNGEN: len(lage["offen"]),
                  GRUPPE_LUECKEN: len(luecken)}
        aus: dict[str, Any] = {
            "ok": True,
            "name": "Fahrtenbuch",
            "auto": self.kern.name_v,
            "konto": lage["buchungen"] is not None,
            "paperless": paperless,
            "anzahl": anzahl,
            "verworfen_anzahl": len(lage["verworfen"]),
            "regeln": len(self.regeln),
        }
        if tb is not None and not nur_anzahl:  # ab 1.17.0: „war eine Dublette“ – nur Meldung, zählt nicht mit
            aus["meldungen"] = tb.dubletten_meldungen()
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
                "eintraege": [{**self._vorschlag_eintrag(v), **self._regel_zahlungen(v, lage)} for v in lage["vorschlaege"]]
                + [self._zahlung_eintrag(b, letzt) for b in lage["offen"]],
            }
            if self.konto_fehler:
                gruppe["fehler"] = self.konto_fehler
            if mit_verworfen:
                gruppe["verworfen"] = [self._regel_eintrag(r, lage) for r in self.regeln] + [
                    self._zahlung_eintrag(b, letzt, verworfen=True, regel=lage["per_regel"].get(str(b["id"])))
                    for b in lage["verworfen"]]
            gruppen.append(gruppe)
        entschieden = [t for t in reversed(tankungen)
                       if t.get("luecke_stimmt") or (t.get("luecke") or {}).get("status") == "aus"]
        if luecken or entschieden:
            gruppe = {
                "key": GRUPPE_LUECKEN,
                "titel": "Fehlt ein Tankbeleg?",
                "kurz": "Fehlende Tankbelege",
                "icon": "mdi:gas-station-off-outline",
                "text": (f"Zwischen zwei Volltankungen des {self.kern.name_v} passen die getankten Liter nicht zu den "
                         f"gefahrenen Kilometern (Verbrauch unter {_z(logik.LUECKE_ANTEIL * 100, 0)} % des üblichen).\n"
                         f"Bis du entscheidest, zählt der Zeitraum nicht im Verbrauch und in den Kosten je 100 km.\n"
                         f"Eine Abbuchung nachtragen: Die Liter rechnet das Fahrtenbuch aus Betrag und Literpreis der "
                         f"Tankungen davor und danach, ein km-Stand ist nicht nötig.\n"
                         f"„Zeitraum nicht mitrechnen“ lässt ihn dauerhaft weg, gerechnet wird ab der letzten "
                         f"Volltankung neu. „Stimmt so“ zählt ihn mit."),
                "leer": "Liter und Kilometer passen zusammen.",
                "eintraege": [self._luecke_eintrag(t, tankungen, lage) for t in luecken],
            }
            if mit_verworfen:
                gruppe["verworfen"] = [self._luecke_erledigt(t) for t in entschieden]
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

    def _paar(self, v: dict[str, Any], t: dict[str, Any]) -> list[dict[str, Any]]:
        """Beleg und schon eingetragene Tankung direkt unter der Frage (Feld paar, peBs Assistent ab 1.91.0)."""
        w = v.get("werte") or {}

        def angaben(liter: Any, betrag: Any, datum: Any) -> list[list[Any]]:
            return [["Datum", logik._datum_de(str(datum or "")[:10]), False],
                    ["Liter", f"{_z(liter, 2)} l" if konto.zahl(liter) else "nicht lesbar",
                     not self._gleich(w.get("liter"), t.get("liter"))],
                    ["Betrag", _eur(betrag) if konto.zahl(betrag) else "nicht lesbar",
                     not self._gleich(w.get("betrag"), t.get("eur"))]]

        neu: dict[str, Any] = {"titel": "Neuer Beleg", "text": str(w.get("tankstelle") or ""),
                               "angaben": angaben(w.get("liter"), w.get("betrag"), w.get("datum") or v.get("datum")),
                               "datei": f"{TANKBELEG_URL}/{v['id']}", "paperless_id": v.get("paperless_id")}
        alt: dict[str, Any] = {"titel": "Schon eingetragen – bleibt", "text": f"{logik._tsd(t.get('km') or 0)} km",
                               "angaben": angaben(t.get("liter"), t.get("eur"), t.get("datum"))}
        beleg = self.kern.tankbelege.belege.get(str(t.get("beleg") or ""))
        if beleg is not None:
            alt.update(datei=f"{TANKBELEG_URL}/{t['beleg']}", paperless_id=beleg.get("paperless_id"))
        return [neu, alt]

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
        tb = self.kern.tankbelege
        gleich = tb.aehnliche_tankung(v) if tb is not None else None  # ab 1.17.0
        if gleich is not None:
            hinweis = (f"Am {logik._datum_de(gleich.get('datum'))} steht schon eine ähnliche Tankung im Fahrtenbuch. „Ja“ "
                       + ("nimmt diesen Beleg heraus, die Tankung hat schon einen." if gleich.get("beleg") else
                          "hängt diesen Beleg an die Tankung.") + (f" {hinweis}" if hinweis else ""))
        return {
            "id": str(v["id"]),
            "datum": str(v.get("datum") or ""),
            "titel": ("Ist das doppelt? " if gleich else "") + str(w.get("tankstelle") or "Tankbeleg"),
            **({"paar": self._paar(v, gleich)} if gleich is not None else {}),
            "unter": unter,
            "betrag": betrag,
            "hinweis": hinweis,
            "paperless_id": v.get("paperless_id"),
            # peBs-Verbund (ab 1.15.0): Bezüge für „Dazu in anderen Integrationen“ im peBs Assistenten
            "bezuege": ([f"paperless:{v['paperless_id']}"] if v.get("paperless_id") else [])
            + ([f"buchung:{zahlung['id']}"] if zahlung is not None and zahlung.get("id") else []),
            # Datei zum Ansehen (angemeldet, signieren), Vorschaubild nur bei Fotos
            "datei": f"{TANKBELEG_URL}/{v['id']}",
            "bild": f"{TANKBELEG_URL}/{v['id']}" if str(v.get("typ") or "").startswith("image/") else "",
            "felder": self._felder(self._km_feld(letzt), konto.zahl(w.get("liter")), betrag, str(v.get("datum") or "")),
            "aktionen": [
                *([{"key": "ja", "name": "Ja, dieselbe Tankung", "icon": "mdi:check", "haupt": True}] if gleich else []),
                {"key": "eintragen", "name": "Nein, als eigene Tankung eintragen" if gleich else "Als Tankung eintragen",
                 "icon": "mdi:gas-station", "formular": True, "haupt": not gleich},
                {"key": "verwerfen", "name": "Verwerfen", "icon": "mdi:close-circle-outline",
                 "frage": "Beleg verwerfen? In Paperless bleibt er, im Fahrtenbuch wird er nicht mehr vorgeschlagen."},
            ],
        }

    @staticmethod
    def _regel_text(r: dict[str, Any]) -> str:
        return f"„{r.get('wer')}“ bis {_eur(r.get('bis') or 0)}"

    def _vorschlag_eintrag(self, v: dict[str, Any]) -> dict[str, Any]:
        spanne = _eur(v["von"]) if abs(v["von"] - v["hoechst"]) < 0.005 else f"{_eur(v['von'])} bis {_eur(v['hoechst'])}"
        return {
            "id": f"{REGEL_VORSCHLAG}{v['key']}",
            "art": "vorschlag",
            "datum": "",
            "titel": f"Regel für „{v['name']}“?",
            "unter": f"{v['anzahl']} kleine Zahlungen ({spanne}) – künftig automatisch „Kein Tankbeleg“",
            "betrag": None,
            "hinweis": "Gilt auch für die offenen Zahlungen; einzelne holst du unter „Verworfen“ zurück.",
            "felder": [
                {"key": "wer", "name": "Empfänger enthält", "typ": "text", "pflicht": True, "wert": v["name"]},
                {"key": "bis", "name": "bis Betrag", "typ": "zahl", "einheit": "€", "pflicht": True, "schritt": 0.01,
                 "min": 0.01, "max": konto.REGEL_MAX_BIS, "wert": v["bis"],
                 "hinweis": "höhere Zahlungen bleiben zum Entscheiden"},
            ],
            "aktionen": [
                {"key": "regel", "name": "Regel anlegen", "icon": "mdi:filter-check-outline", "formular": True,
                 "haupt": True},
                {"key": "regel_nein", "name": "Nein danke", "icon": "mdi:close"},
            ],
        }

    @staticmethod
    def _regel_zahlungen(v: dict[str, Any], lage: dict[str, Any]) -> dict[str, Any]:
        """Ab 1.23.0: die Zahlungen hinter einem Regel-Vorschlag."""
        n = konto.norm(v["name"])
        treffer = [b for b in [*lage["offen"], *lage["verworfen"]] if n and n in konto.norm(b.get("gegenpartei"))
                   and konto.betrag_von(b) <= v["hoechst"] + 0.005][:12]
        return {"details": [{"id": str(b["id"]), "datum": str(b.get("datum") or "")[:10],
                             "titel": str(b.get("gegenpartei") or ""), "text": str(b.get("zweck") or ""),
                             "betrag": konto.betrag_von(b)} for b in treffer],
                "details_titel": f"{len(treffer)} Zahlungen dazu"} if treffer else {}

    def _regel_eintrag(self, r: dict[str, Any], lage: dict[str, Any]) -> dict[str, Any]:
        n = sum(1 for x in lage["per_regel"].values() if x.get("id") == r["id"])
        return {
            "id": f"{REGEL_IST}{r['id']}",
            "art": "regel",
            "datum": "",
            "titel": f"Regel: {self._regel_text(r)} ist kein Tankbeleg",
            "unter": f"{n} {'Zahlung' if n == 1 else 'Zahlungen'} der letzten {KONTO_TAGE} Tage danach verworfen",
            "betrag": None,
            "aktionen": [{"key": "regel_loeschen", "name": "Regel löschen", "icon": "mdi:delete-outline",
                          "frage": "Regel löschen? Was sie verworfen hat, steht dann wieder zum Entscheiden da."}],
        }

    def _zahlung_eintrag(self, b: dict[str, Any], letzt: tuple[int, str] | None,
                         verworfen: bool = False, regel: dict[str, Any] | None = None) -> dict[str, Any]:
        eintrag: dict[str, Any] = {
            "id": str(b["id"]),
            "datum": str(b.get("datum") or "")[:10],
            "titel": str(b.get("gegenpartei") or "Tankstelle"),
            "unter": str(b.get("konto") or "") + (f" · per Regel {self._regel_text(regel)}" if regel else ""),
            "betrag": konto.betrag_von(b),
            "bezuege": [f"buchung:{b['id']}"],  # peBs-Verbund (ab 1.15.0): Buchung aus peBs Kontoauszüge
        }
        if verworfen:
            eintrag["aktionen"] = [{"key": "wiederherstellen", "name": "Wiederherstellen", "icon": "mdi:undo"}]
            return eintrag
        # ab 1.23.0: alles, was zum Entscheiden nötig ist – Buchungstext und die letzten Tankungen zum Vergleichen
        tab = [{"name": n, "wert": str(w)} for n, w in (("Buchungstext", b.get("zweck")), ("Art", b.get("umsatzart")),
                                                        ("Kategorie", "/".join(x for x in (b.get("kategorie"),
                                                                                           b.get("unterkategorie")) if x)))
               if w]
        vorher = [t for t in self._ausgewertet() if str(t.get("datum") or "")[:10] <= eintrag["datum"]][-3:]
        for t in reversed(vorher):
            tab.append({"name": f"Tankung {logik._datum_de(str(t['datum'])[:10])}", "blass": True,
                        "wert": " · ".join(x for x in (_eur(t["eur"]) if t.get("eur") else "",
                                                       f"{_z(t['liter'], 2)} l" if t.get("liter") else "",
                                                       f"{logik._tsd(t['km_stand'])} km" if t.get("km_stand") else "") if x)})
        if tab:
            eintrag.update(tabelle=tab, tabelle_titel="Buchung und die letzten Tankungen davor")
        eintrag["felder"] = self._felder(self._km_feld(letzt), None, konto.betrag_von(b), eintrag["datum"])
        eintrag["aktionen"] = [
            {"key": "eintragen", "name": "Als Tankung eintragen", "icon": "mdi:gas-station", "formular": True,
             "haupt": True},
            {"key": "verwerfen", "name": "Kein Tankbeleg", "icon": "mdi:close-circle-outline"},
            {"key": "hochladen", "name": "Beleg hochladen", "icon": "mdi:camera-outline", "art": "hochladen"},
        ]
        return eintrag

    # ------------------------------------------------------------ Fehlt ein Tankbeleg? (ab 1.19.0)

    def _ausgewertet(self) -> list[dict[str, Any]]:
        return logik._tankungen_auswerten(self.kern._annahme_l100())

    def _literpreis(self, t: dict[str, Any], tankungen: list[dict[str, Any]]) -> float:
        """Mittel aus dem Literpreis der Volltankung davor und der Tankung am Ende des Zeitraums."""
        i = next((n for n, x in enumerate(tankungen) if x["id"] == t["id"]), 0)
        davor = next((x for x in reversed(tankungen[:i]) if x.get("voll", True)), None)
        preise = [p for x in (davor, t) if x is not None and (p := konto.zahl(x.get("preis_l"))) and p > 0]
        return sum(preise) / len(preise) if preise else self.kern._benzinpreis()

    def _luecke_zahlungen(self, t: dict[str, Any], tankungen: list[dict[str, Any]], lage: dict[str, Any]
                          ) -> list[dict[str, Any]]:
        """Abbuchungen im Zeitraum, die die fehlende Tankung sein können – auch von Hand verworfene, die beste zuerst."""
        lk = t["luecke"]
        von, bis = konto.tag(lk["von"]), konto.tag(lk["bis"])
        if von is None or bis is None:
            return []
        preis = self._literpreis(t, tankungen)
        passend = []
        for b in lage["offen"] + [x for x in lage["verworfen"] if str(x["id"]) not in lage["per_regel"]]:
            tag = konto.tag(b.get("datum"))
            if tag is None or not von <= tag <= bis + datetime.timedelta(days=konto.TAGE_TOLERANZ):
                continue
            liter = konto.betrag_von(b) / preis
            l100 = (lk["liter"] + liter) / lk["km"] * 100
            if lk["soll"] and l100 > lk["soll"] * 1.4:
                continue
            passend.append({"b": b, "liter": round(liter, 2), "preis": preis, "l100": l100})
        return sorted(passend, key=lambda p: abs(p["l100"] - (lk["soll"] or p["l100"])))[:3]

    def _luecke_eintrag(self, t: dict[str, Any], tankungen: list[dict[str, Any]], lage: dict[str, Any]
                        ) -> dict[str, Any]:
        lk = t["luecke"]
        zahlungen = self._luecke_zahlungen(t, tankungen, lage)
        weg = {str(b["id"]) for b in lage["verworfen"]}
        zeilen = [f"Üblich sind rund {_z(lk['soll'], 1)} l/100 km – es fehlen etwa {_z(lk['fehlt'], 0)} l."]
        for p in zahlungen:
            b = p["b"]
            zeilen.append(f"Passt vielleicht: {b.get('gegenpartei') or 'Abbuchung'}, {_eur(konto.betrag_von(b))} am "
                          f"{logik._datum_de(b.get('datum'))}{' (' + str(b.get('konto')) + ')' if b.get('konto') else ''}"
                          f"{', bisher als „Kein Tankbeleg“ verworfen' if str(b['id']) in weg else ''} – etwa "
                          f"{_z(p['liter'], 0)} l, damit {_z(p['l100'], 1)} l/100 km.")
        return {
            "id": str(t["id"]),
            "datum": str(t.get("datum") or ""),
            "titel": f"Fehlt eine Tankung zwischen {logik._datum_de(lk['von'])} und {logik._datum_de(lk['bis'])}?",
            "unter": f"{logik._tsd(lk['km'])} km mit nur {_z(lk['liter'], 2)} l – das wären {_z(lk['l100'], 1)} l/100 km",
            "betrag": None,
            "hinweis": "\n".join(zeilen),
            "bezuege": [f"buchung:{p['b']['id']}" for p in zahlungen],
            "felder": [
                {"key": "betrag", "name": "Betrag", "typ": "zahl", "einheit": "€", "schritt": 0.01, "min": 0, "max": 500,
                 "hinweis": "Betrag oder Liter genügt"},
                {"key": "liter", "name": "Liter", "typ": "zahl", "einheit": "l", "schritt": 0.01, "min": 0, "max": 200},
                {"key": "datum", "name": "Datum", "typ": "datum", "wert": "", "hinweis": "ungefähr reicht"},
            ],
            "aktionen": [
                *({"key": f"zahlung:{p['b']['id']}", "icon": "mdi:bank-check", "haupt": i == 0,
                   "name": f"{_eur(konto.betrag_von(p['b']))} vom {logik._datum_de(p['b'].get('datum'))} nachtragen"}
                  for i, p in enumerate(zahlungen)),
                {"key": "nachtragen", "name": "Ohne Beleg nachtragen …", "icon": "mdi:gas-station", "formular": True},
                {"key": "aus", "name": "Zeitraum nicht mitrechnen", "icon": "mdi:calendar-remove-outline"},
                {"key": "stimmt", "name": "Stimmt so", "icon": "mdi:check"},
            ],
        }

    @staticmethod
    def _luecke_erledigt(t: dict[str, Any]) -> dict[str, Any]:
        lk = t.get("luecke") or {"von": t.get("intervall_von"), "bis": t.get("datum"), "km": t.get("intervall_km"),
                                 "l100": t.get("l100")}
        return {
            "id": str(t["id"]),
            "datum": str(t.get("datum") or ""),
            "titel": f"{logik._datum_de(lk['von'])} bis {logik._datum_de(lk['bis'])}: "
                     f"{'nicht mitgerechnet' if t.get('luecke') else 'stimmt so'}",
            "unter": f"{logik._tsd(lk['km'])} km · {_z(lk['l100'], 1)} l/100 km",
            "betrag": None,
            "aktionen": [{"key": "neu", "name": "Neu entscheiden", "icon": "mdi:undo"}],
        }

    async def _luecke(self, tid: str, aktion: str, werte: dict[str, Any]) -> dict[str, Any]:
        tankungen = self._ausgewertet()
        t = next((x for x in tankungen if str(x["id"]) == tid), None)
        roh = logik._finden("tankung", tid)
        if t is None or roh is None:
            return {"ok": False, "fehler": "Die Tankung gibt es nicht mehr."}
        if aktion == "neu":
            if roh.pop("luecke_wahl", None) is None:
                return {"ok": False, "fehler": "Zu diesem Zeitraum gibt es keine Entscheidung."}
            await self.kern._nach_aenderung()
            return {"ok": True, "text": "Entscheidung zurückgenommen – der Zeitraum wird neu geprüft."}
        lk = t.get("luecke") or {}
        if lk.get("status") != "offen":
            return {"ok": False, "fehler": "Dieser Zeitraum ist schon geklärt."}
        if aktion in ("aus", "stimmt"):
            roh["luecke_wahl"] = {"art": aktion, "km": lk["km"], "liter": lk["liter"]}
            await self.kern._nach_aenderung()
            return {"ok": True, "text": "Der Zeitraum zählt nicht mehr mit – gerechnet wird ab der Volltankung vom "
                                        f"{logik._datum_de(lk['bis'])} neu." if aktion == "aus" else
                                        "Gut – der Zeitraum zählt so mit."}
        preis = self._literpreis(t, tankungen)
        if aktion.startswith("zahlung:"):
            lage = await self._lage()
            bid = aktion.removeprefix("zahlung:")
            p = next((x for x in self._luecke_zahlungen(t, tankungen, lage) if str(x["b"]["id"]) == bid), None)
            if p is None:
                return {"ok": False, "fehler": "Diese Abbuchung passt nicht mehr zum Zeitraum."}
            b = p["b"]
            betrag, liter, geschaetzt = konto.betrag_von(b), p["liter"], True
            datum, notiz = str(b.get("datum") or "")[:10], str(b.get("gegenpartei") or "")
        elif aktion == "nachtragen":
            betrag, liter = konto.zahl(werte.get("betrag")) or 0.0, konto.zahl(werte.get("liter")) or 0.0
            if betrag <= 0 and liter <= 0:
                return {"ok": False, "fehler": "Bitte den Betrag oder die Liter angeben (ungefähr reicht). Weißt du "
                                              "beides nicht, nimm „Zeitraum nicht mitrechnen“."}
            geschaetzt = betrag <= 0 or liter <= 0
            if liter <= 0:
                liter = betrag / preis
            elif betrag <= 0:
                betrag = liter * preis
            von, bis = konto.tag(lk["von"]), konto.tag(lk["bis"])
            tag = konto.tag(werte.get("datum")) or von + (bis - von) / 2
            if not von <= tag <= bis:
                return {"ok": False, "fehler": f"Das Datum muss zwischen {logik._datum_de(lk['von'])} und "
                                              f"{logik._datum_de(lk['bis'])} liegen."}
            datum, notiz = tag.isoformat(), ""
        else:
            return {"ok": False, "fehler": f"Unbekannte Aktion „{aktion}“."}
        neu = {
            "id": logik._neue_id("t", datum + "T12:00:00", logik._DB["tankungen"]),
            "datum": datum, "km": self._km_schaetzen(t, tankungen, datum), "liter": round(liter, 2),
            "preis_l": round(betrag / liter, 3), "eur": round(betrag, 2),
            # als Teilbetankung: Die Liter zählen im Zeitraum mit, ohne dass es einen echten km-Stand braucht
            "voll": False, "notiz": " · ".join(x for x in (notiz, "ohne Beleg nachgetragen") if x),
            "preis_quelle": "geschätzt" if geschaetzt else "eingetragen", "km_geschaetzt": True,
        }
        if geschaetzt:
            neu["geschaetzt"] = True
        logik._DB["tankungen"].append(neu)
        await self.kern._nach_aenderung()
        if aktion.startswith("zahlung:"):
            s = konto.schluessel(b)
            self.verworfen = [v for v in self.verworfen if v.get("id") != str(b["id"]) and v.get("schluessel") != s]
            await self._speichern()
        jetzt = next(x for x in self._ausgewertet() if str(x["id"]) == tid)
        danach = (f"Der Zeitraum kommt damit auf {_z(jetzt['l100'], 1)} l/100 km und zählt wieder mit."
                  if jetzt.get("l100") is not None else "Es fehlen noch immer Liter – der Zeitraum bleibt offen.")
        return {"ok": True, "id": neu["id"], "text": f"Nachgetragen: {_z(liter, 2)} l, {_eur(betrag)}. {danach}"}

    @staticmethod
    def _km_schaetzen(t: dict[str, Any], tankungen: list[dict[str, Any]], datum: str) -> int:
        """km-Stand nach dem Tag zwischen den beiden Tankungen darum herum – nur zum Einsortieren."""
        tag = konto.tag(datum)
        i = next(n for n, x in enumerate(tankungen) if x["id"] == t["id"])
        start = next(n for n in range(i - 1, -1, -1) if tankungen[n].get("voll", True))
        davor, danach = tankungen[start], t
        for x in tankungen[start + 1:i]:
            if konto.tag(x.get("datum")) <= tag:
                davor = x
            else:
                danach = x
                break
        a, b = int(davor["km"]), int(danach["km"])
        t0, t1 = konto.tag(davor.get("datum")), konto.tag(danach.get("datum"))
        teil = (tag - t0).days / (t1 - t0).days if t1 > t0 else 0.5
        return min(max(a + 1, round(a + (b - a) * min(max(teil, 0.0), 1.0))), max(b - 1, a))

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
        if gruppe == "meldung" and self.kern.tankbelege is not None:  # ab 1.17.0
            return await self.kern.tankbelege.dublette_antwort(eid, aktion)
        if gruppe == GRUPPE_BELEGE:
            return await self._beleg(eid, aktion, werte, trotzdem)
        if gruppe == GRUPPE_ZAHLUNGEN:
            return await self._zahlung(eid, aktion, werte, trotzdem)
        if gruppe == GRUPPE_LUECKEN:  # ab 1.19.0
            return await self._luecke(eid, aktion, werte)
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
        if aktion == "ja":  # ab 1.17.0: „Ist das doppelt?“ – dieselbe Tankung
            t = tb.aehnliche_tankung(v)
            if t is None:
                return {"ok": False, "fehler": "Die ähnliche Tankung gibt es nicht mehr."}
            if t.get("beleg"):
                await tb.verwerfen([bid])
                return {"ok": True, "text": "War doppelt – der Beleg ist heraus, die Tankung bleibt, wie sie ist."}
            t["beleg"] = bid
            w = v.get("werte") or {}
            if t.get("geschaetzt") and konto.zahl(w.get("liter")):  # ab 1.19.0: echte Liter statt der geschätzten
                t["liter"] = round(float(w["liter"]), 2)
                t["preis_l"] = round(konto.zahl(w.get("preis_l")) or t["eur"] / t["liter"], 3)
                t["preis_quelle"] = "eingetragen"
                t.pop("geschaetzt", None)
            await self.kern._nach_aenderung()
            tb._melden()
            return {"ok": True, "text": f"Beleg an die Tankung vom {logik._datum_de(t.get('datum'))} gehängt."}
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

    async def _regel(self, rid: str, aktion: str, werte: dict[str, Any]) -> dict[str, Any]:
        if rid.startswith(REGEL_IST):
            if aktion != "regel_loeschen":
                return {"ok": False, "fehler": f"Unbekannte Aktion „{aktion}“."}
            r = next((x for x in self.regeln if x["id"] == rid.removeprefix(REGEL_IST)), None)
            if r is None:
                return {"ok": False, "fehler": "Diese Regel gibt es nicht mehr."}
            self.regeln.remove(r)
            await self._speichern()
            return {"ok": True, "text": f"Regel {self._regel_text(r)} gelöscht – was sie verworfen hat, steht wieder "
                                        f"zum Entscheiden da."}
        key = rid.removeprefix(REGEL_VORSCHLAG)
        if aktion == "regel_nein":
            if key and key not in self.abgelehnt:
                self.abgelehnt.append(key)
                await self._speichern()
            return {"ok": True, "text": "Gut – dafür schlage ich keine Regel mehr vor."}
        if aktion != "regel":
            return {"ok": False, "fehler": f"Unbekannte Aktion „{aktion}“."}
        wer = str(werte.get("wer") or "").strip()[:60]
        bis = konto.zahl(werte.get("bis"))
        if len(konto.norm(wer)) < 2:
            return {"ok": False, "fehler": "Bitte den Empfänger angeben (mindestens 2 Buchstaben)."}
        if bis is None or bis <= 0:
            return {"ok": False, "fehler": "Bitte den Höchstbetrag angeben."}
        if bis > konto.REGEL_MAX_BIS:
            return {"ok": False, "fehler": f"Höchstens {_eur(konto.REGEL_MAX_BIS)} – sonst verschwänden echte "
                                          f"Tankungen."}
        regel = {"id": secrets.token_hex(4), "wer": wer, "bis": round(bis, 2),
                 "zeit": logik._jetzt().isoformat(timespec="seconds")}
        lage = await self._lage()
        n = sum(1 for b in lage["offen"] if konto.regel_passt(regel, b))
        self.regeln.append(regel)
        await self._speichern()
        return {"ok": True, "text": f"Regel angelegt: Zahlungen an {self._regel_text(regel)} sind künftig kein "
                                    f"Tankbeleg{f' – {n} offene damit erledigt' if n else ''}. Löschen kannst du "
                                    f"sie unter „Verworfen“."}

    async def _zahlung(self, zid: str, aktion: str, werte: dict[str, Any], trotzdem: bool) -> dict[str, Any]:
        if zid.startswith((REGEL_VORSCHLAG, REGEL_IST)):
            return await self._regel(zid, aktion, werte)
        lage = await self._lage()
        b = next((x for x in (lage["buchungen"] or []) if str(x.get("id")) == zid), None)
        if aktion == "wiederherstellen":
            vorher = len(self.verworfen)
            schluessel = konto.schluessel(b) if b is not None else None
            self.verworfen = [v for v in self.verworfen if v.get("id") != zid and (
                schluessel is None or v.get("schluessel") != schluessel)]
            per_regel = b is not None and str(b["id"]) in lage["per_regel"]
            if per_regel and not konto.verworfen_finden(b, self.ausnahmen):
                self.ausnahmen.append({"id": str(b["id"]), "schluessel": konto.schluessel(b),
                                       "zeit": logik._jetzt().isoformat(timespec="seconds")})
            if len(self.verworfen) == vorher and not per_regel:
                return {"ok": False, "fehler": "Diese Zahlung war nicht verworfen."}
            await self._speichern()
            return {"ok": True, "text": "Wiederhergestellt – die Zahlung steht wieder zum Entscheiden da"
                                        + (" (Ausnahme von der Regel)." if per_regel else ".")}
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
