"""Ladebelege: Rechnungen lesen (Attrappe), abgleichen, eintragen, anzeigen – ohne Zugangsdaten preiszugeben."""

from __future__ import annotations

import json
import os
from types import SimpleNamespace
from typing import Any

import ha_attrappe
import pytest
from conftest import datei_lesen, datei_schreiben, dienst, einrichten, leeres_buch, zustand

from custom_components.fahrtenbuch import belege

PASSWORT = "geheim-App-Passwort-123"


def imap_eintrag(hass: ha_attrappe.FakeHass) -> None:
    hass.config_entries.liste.append(
        SimpleNamespace(
            domain="imap",
            entry_id="imap1",
            title="Postfach",
            data={"server": "imap.gmail.com", "port": 993, "username": "jemand@example.org", "password": PASSWORT},
        )
    )


def buch_mit_ladung() -> dict[str, Any]:
    b = leeres_buch()
    b["ladungen"] = [
        {
            "id": "l-20261120-1400",
            "art": "unterwegs",
            "t0": "2026-11-20T14:00:00+01:00",
            "t1": "2026-11-20T14:40:00+01:00",
            "odo": 10100,
            "soc_vor": 30.0,
            "soc_nach": 70.0,
            "dc": True,
            "ort": {"lat": 51.0, "lon": 11.0, "zonen": []},
        },
    ]
    return b


class Postfach:
    """Ersatz für belege.belege_holen: liefert vorgegebene Rechnungen und merkt sich die Aufrufe."""

    def __init__(self, rechnungen: dict[str, Any]) -> None:
        self.rechnungen = rechnungen
        self.aufrufe: list[dict[str, Any]] = []

    def __call__(self, zugang: dict[str, Any], suche: str, bekannte: list[str], max_neu: int) -> dict[str, Any]:
        self.aufrufe.append({"zugang": dict(zugang), "suche": suche, "bekannte": list(bekannte), "max_neu": max_neu})
        neu = {k: v for k, v in self.rechnungen.items() if k not in bekannte}
        return {"uids": list(self.rechnungen), "neu": neu}


def enbw(kwh: float | None, eur: float) -> dict[str, Any]:
    return {
        "5": {
            "datum": "2026-12-01T09:00:00+01:00",
            "anbieter": "EnBW mobility+",
            "sitzungen": [
                {
                    "start": "2026-11-20T14:05:00+01:00",
                    "ende": "2026-11-20T14:38:00+01:00",
                    "kwh": kwh,
                    "eur": eur,
                    "ort": "Musterstraße 1",
                }
            ],
        }
    }


@pytest.fixture
def postfach(monkeypatch: pytest.MonkeyPatch) -> Postfach:
    p = Postfach(enbw(30.0, 15.9))
    monkeypatch.setattr(belege, "belege_holen", p)
    return p


async def starten(hass: ha_attrappe.FakeHass, buch: dict[str, Any] | None = None) -> ha_attrappe.ConfigEntry:
    imap_eintrag(hass)
    datei_schreiben(hass, "fahrtenbuch.json", buch or buch_mit_ladung())
    return await einrichten(hass, ladebelege=True)


def alles_text(hass: ha_attrappe.FakeHass) -> str:
    teile = []
    ordner = hass.config.path("fahrtenbuch")
    for name in os.listdir(ordner):
        with open(os.path.join(ordner, name), encoding="utf-8") as datei:
            teile.append(datei.read())
    for st in hass.states.async_all():
        teile.append(json.dumps(st.attributes, ensure_ascii=False, default=str))
    return "\n".join(teile)


async def test_eindeutige_rechnung_wird_eingetragen(hass: ha_attrappe.FakeHass, postfach: Postfach) -> None:
    await starten(hass)
    assert "sensor.ladebelege" in hass.entitaeten
    erg = await dienst(hass, "ladebelege_suchen")
    assert erg == {
        "ok": True,
        "fehler": "",
        "ohne_preis": 1,
        "eingetragen": 1,
        "vorschlaege": 0,
        "ohne_beleg": 0,
        "rechnungen": 1,
    }
    assert postfach.aufrufe[0]["suche"] == belege.SUCHE and postfach.aufrufe[0]["max_neu"] == 40
    lad = datei_lesen(hass)["ladungen"][0]
    assert (lad["betrag"], lad["kwh_eingetragen"]) == (15.9, 30.0)
    assert lad["notiz"] == "Preis aus Rechnung EnBW mobility+ vom 01.12.2026"
    s = zustand(hass, "sensor.ladebelege")
    assert s.state == "0" and s.attributes["eingetragen"] == 1
    assert "Zuletzt eingetragen" in s.attributes["md"]
    assert datei_lesen(hass, "ladebelege_status.json")["erledigt"]["l-20261120-1400"]["beleg_eur"] == 15.9
    assert "5" in datei_lesen(hass, "ladebelege.json")["belege"]
    # Zweiter Lauf: Rechnung schon bekannt, nichts mehr offen – kein Postfach-Zugriff
    erg2 = await dienst(hass, "ladebelege_suchen")
    assert erg2["ohne_preis"] == 0 and len(postfach.aufrufe) == 1
    assert PASSWORT not in alles_text(hass)


async def test_unsicherer_treffer_wird_vorschlag(hass: ha_attrappe.FakeHass, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(belege, "belege_holen", Postfach(enbw(10.0, 6.0)))
    await starten(hass)
    probe = await dienst(hass, "ladebelege_suchen", probelauf=True)
    assert probe["ergebnis"][0]["status"] == "vorschlag"
    assert "betrag" not in datei_lesen(hass)["ladungen"][0]
    erg = await dienst(hass, "ladebelege_suchen")
    assert erg["vorschlaege"] == 1 and erg["eingetragen"] == 0
    s = zustand(hass, "sensor.ladebelege")
    assert s.state == "1" and "Bitte prüfen" in s.attributes["md"]
    erg = await dienst(hass, "ladebelege_uebernehmen")
    assert erg["eingetragen"] == 1
    assert datei_lesen(hass)["ladungen"][0]["betrag"] == 6.0


async def test_ohne_imap_zugang(hass: ha_attrappe.FakeHass, postfach: Postfach) -> None:
    datei_schreiben(hass, "fahrtenbuch.json", buch_mit_ladung())
    await einrichten(hass, ladebelege=True)
    erg = await dienst(hass, "ladebelege_suchen")
    assert erg["ok"] is False and "IMAP" in erg["fehler"]
    assert "⚠️" in zustand(hass, "sensor.ladebelege").attributes["md"]
    assert (await dienst(hass, "ladebelege_erkunden"))["ok"] is False


async def test_neue_rechnungsmail_loest_suche_aus(hass: ha_attrappe.FakeHass, postfach: Postfach) -> None:
    await starten(hass)
    hass.spaeter.clear()  # Suche 90 s nach dem Start
    hass.bus.async_fire("imap_content", {"sender": "newsletter@shop.example", "subject": "Neuheiten"})
    assert hass.spaeter == []
    hass.bus.async_fire("imap_content", {"sender": "rechnung@enbw.com", "subject": "Ihre Rechnung"})
    hass.bus.async_fire("imap_content", {"sender": "rechnung@enbw.com", "subject": "Ihre Rechnung 2"})
    assert len(hass.spaeter) == 1 and hass.spaeter[0][0] == 60
    await hass.spaeter_ausloesen()
    assert len(postfach.aufrufe) == 1
    assert datei_lesen(hass)["ladungen"][0]["betrag"] == 15.9


async def test_taeglich_und_nach_dem_start(hass: ha_attrappe.FakeHass, postfach: Postfach) -> None:
    await starten(hass)
    assert [v for v, _ in hass.spaeter] == [90]
    await hass.uhrzeit(7, 20)
    assert len(postfach.aufrufe) == 1


async def test_stand_der_pyscript_fassung_wird_uebernommen(hass: ha_attrappe.FakeHass, postfach: Postfach) -> None:
    alt = {
        "erledigt": {
            "l-x": {
                "id": "l-x",
                "zeit": "2026-11-20T10:00:00",
                "beleg_eur": 9.5,
                "anbieter": "Chargemap",
                "start": "2026-11-19T10:00:00+01:00",
                "ort": "Irgendwo",
            }
        },
        "vorschlaege": [],
        "offen": [],
        "anbieter": ["Chargemap"],
        "rechnungen": 3,
        "stand": "2026-11-22T07:20:00",
    }
    ha_attrappe.RestoreDaten.last_states = {
        "pyscript.ladebelege_speicher": ha_attrappe.StoredState(
            ha_attrappe.State("pyscript.ladebelege_speicher", "3", alt)
        )
    }
    await starten(hass)
    assert datei_lesen(hass, "ladebelege_status.json")["rechnungen"] == 3
    md = zustand(hass, "sensor.ladebelege").attributes["md"]
    assert "Gelesene Rechnungen: 3 (Chargemap)" in md and "9,50 €" in md


async def test_erkunden_zeigt_rechnungen(hass: ha_attrappe.FakeHass, postfach: Postfach) -> None:
    await starten(hass)
    erg = await dienst(hass, "ladebelege_erkunden", suche="from:enbw.com", max_n=3)
    assert erg["ok"] is True and erg["treffer"] == 1 and "5" in erg["belege"]
    assert postfach.aufrufe[-1]["suche"] == "from:enbw.com" and postfach.aufrufe[-1]["max_neu"] == 3
    assert PASSWORT not in json.dumps(erg)


# ---------------------------------------------------------------- reine Funktionen


def test_abgleich_regeln() -> None:
    ladungen = [
        {
            "id": "a",
            "start": "2026-11-20T14:00:00+01:00",
            "ende": "2026-11-20T15:00:00+01:00",
            "kwh": 20.0,
            "offen": True,
        },
        {"id": "b", "start": "2026-11-21T10:00:00+01:00", "ende": None, "kwh": 30.0, "offen": True},
        {"id": "c", "start": "2026-11-22T10:00:00+01:00", "ende": None, "kwh": 30.0, "offen": False},
    ]
    rechnungen = {
        "1": {
            "datum": "2026-11-23",
            "anbieter": "A",
            "sitzungen": [
                {"start": "2026-11-20T14:10:00+01:00", "kwh": 21.0, "eur": 10.0},
                {"start": "2026-11-21T10:30:00+01:00", "kwh": None, "eur": 12.0},
            ],
        },
    }
    erg = {e["id"]: e for e in belege._abgleich(ladungen, rechnungen, [])}
    assert erg["a"]["status"] == "sicher" and erg["a"]["beleg_eur"] == 10.0
    assert erg["b"]["status"] == "sicher" and erg["b"]["beleg_kwh"] is None  # ohne kWh, nah am Start
    assert "c" not in erg
    erg = {e["id"]: e for e in belege._abgleich(ladungen, rechnungen, ["a"])}
    assert erg["a"]["status"] == "vorschlag"  # schon einmal eingetragen, Preis wieder gelöscht


def test_rechnungen_lesen() -> None:
    enbw_text = (
        "1 20.11.2026 Musterstraße 1, Musterstadt\n12,34 kWh 5,67 €\nLadestart: 20.11.2026 14:05:00\n"
        "Ladeende: 20.11.2026 14:38:00\nDetails\n"
    )
    sitz = belege._enbw(enbw_text)
    assert sitz[0]["kwh"] == 12.34 and sitz[0]["eur"] == 5.67 and sitz[0]["ort"].startswith("Musterstraße")
    einzeln = belege._einzeln(
        "Ladevorgang\nStart: 20.11.2026, 14:05\nEnde: 20.11.2026, 14:40\nLademenge: 25,5 kWh\n"
        "Gesamt 10,00 € 1,90 € 11,90 €\n"
    )
    assert einzeln[0]["kwh"] == 25.5 and einzeln[0]["eur"] == 11.9
    assert belege._anbieter_name("mail.enbw.com") == "EnBW mobility+"
    assert belege._anbieter_name("gmail.com") == "weitergeleitete Rechnung"
