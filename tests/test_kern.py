"""Ablauf der Integration: Start, Erkennung live und aus dem Verlauf, Dienste, Sensoren."""

from __future__ import annotations

from datetime import timedelta
import json
import os

import ha_attrappe
import pytest
from conftest import (
    ARBEIT,
    HEIM,
    datei_lesen,
    datei_schreiben,
    dienst,
    einrichten,
    leeres_buch,
    ortszeit,
    zustand,
)

from custom_components.fahrtenbuch import const, kern as kern_modul, logik

UPD = "sensor.auto_letzte_abfrage"


@pytest.fixture(autouse=True)
def _schnell(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kern_modul, "WB_ABGESTECKT_S", 0)


async def datenstand(hass: ha_attrappe.FakeHass, minuten: int, **werte: object) -> None:
    """Neue Fahrzeugdaten melden (Uhr vor, Werte setzen, Zeitpunkt ändern) und die 5 s Wartezeit ablaufen lassen."""
    ha_attrappe.UHR.vor(minutes=minuten)
    namen = {
        "odo": "sensor.auto_km",
        "soc": "sensor.auto_akku",
        "pm": "sensor.auto_zuendung",
        "gun": "binary_sensor.auto_stecker",
        "cnt": "sensor.auto_verbrauch_seit_laden",
        "aa": "binary_sensor.handy_android_auto",
        "cs": "sensor.auto_ladestatus",
    }
    for schluessel, wert in werte.items():
        if schluessel == "ort":
            lat, lon, zonen = wert  # type: ignore[misc]
            hass.states.setzen("device_tracker.auto", "x", {"latitude": lat, "longitude": lon, "in_zones": zonen})
        else:
            eid = namen[schluessel]
            alt = hass.states.get(eid)
            hass.states.setzen(eid, wert, dict(alt.attributes) if alt else {})
    hass.zustand_aendern(UPD, ha_attrappe.UHR.utcnow().isoformat())
    await hass.spaeter_ausloesen()


async def mit_buch(hass: ha_attrappe.FakeHass, **aenderungen: object) -> ha_attrappe.ConfigEntry:
    datei_schreiben(hass, "fahrtenbuch.json", leeres_buch())
    return await einrichten(hass, **aenderungen)


async def test_start_mit_vorhandenem_buch_legt_sensoren_mit_alten_ids_an(hass: ha_attrappe.FakeHass) -> None:
    # Zustände der Pyscript-Fassung (ohne Registry-Eintrag) dürfen keine …_2-IDs erzwingen
    hass.states.setzen("sensor.fahrtenbuch", "alt")
    hass.states.setzen("sensor.fahrtenbuch_stromer_verbrauch", "17")
    await mit_buch(hass)
    for eid in (
        "sensor.fahrtenbuch",
        "sensor.fahrtenbuch_stromer_verbrauch",
        "sensor.fahrtenbuch_stromer_kosten",
        "sensor.fahrtenbuch_benziner_verbrauch",
        "sensor.fahrtenbuch_benziner_kosten",
    ):
        assert eid in hass.entitaeten
    assert "sensor.ladebelege" not in hass.entitaeten
    s = zustand(hass)
    assert s.state == "keine Daten"
    assert s.attributes["version"] == 5
    assert s.attributes["namen"] == {"e": "Stromer", "v": "Benziner", "firma": "Werk"}
    assert s.attributes["annahme_l100"] == 8.0
    assert hass.extra_js == [f"/fahrtenbuch_dateien/fahrtenbuch-karte.js?v={const.VERSION}"]


async def test_pyscript_fassung_blockiert(hass: ha_attrappe.FakeHass) -> None:
    from custom_components import fahrtenbuch  # noqa: PLC0415

    hass.services.vorhanden.add(("pyscript", "ladebelege_suchen"))
    await fahrtenbuch.async_setup(hass, {})
    entry = ha_attrappe.ConfigEntry(hass, {})
    with pytest.raises(ha_attrappe.ConfigEntryNotReady):
        await fahrtenbuch.async_setup_entry(hass, entry)


async def test_fahrt_live_erkannt(hass: ha_attrappe.FakeHass) -> None:
    await mit_buch(hass)
    await datenstand(hass, 1)  # erster Datenstand = Ruhezustand zuhause
    await datenstand(hass, 30, pm="On", odo="10012", soc="76", cnt="3.0", aa="on", ort=(52.02, 10.05, []))
    assert "Fahrt läuft seit" in zustand(hass).attributes["offen"]
    await datenstand(hass, 5, pm="Off", odo="10025", soc="72", cnt="5.5", ort=(ARBEIT[0], ARBEIT[1], ["zone.arbeit"]))
    buch = datei_lesen(hass)
    assert len(buch["fahrten"]) == 1
    f = buch["fahrten"][0]
    assert (f["odo0"], f["odo1"], f["fahrer"]) == (10000, 10025, "Anna")
    antwort = await dienst(hass, "liste", monat="2026-11")
    assert antwort["ok"] is True
    fahrt = antwort["fahrten"][0]
    assert (fahrt["von"], fahrt["nach"], fahrt["km"]) == ("Zuhause", "Werk", 25)
    assert antwort["namen"]["e"] == "Stromer"
    assert antwort["einstellungen"]["strompreis_ct"] == 32.0
    assert antwort["einstellungen"]["strompreis_quelle"] == "Strompreis"
    assert zustand(hass).attributes["letzte_fahrt"] == "Zuhause → Werk (25 km)"
    assert datei_lesen(hass, "zustand.json")["fahrt"] is None


async def test_nur_attribut_aenderung_loest_nichts_aus(hass: ha_attrappe.FakeHass) -> None:
    await mit_buch(hass)
    await hass.spaeter_ausloesen()  # Prüfung nach dem Start
    alt = hass.states.get(UPD)
    hass.zustand_aendern(UPD, alt.state, {"neu": 1})
    assert hass.spaeter == []


async def test_ladung_zuhause_mit_wallbox(hass: ha_attrappe.FakeHass) -> None:
    await mit_buch(hass)
    await datenstand(hass, 1, soc="40")
    hass.zustand_aendern("sensor.wallbox_auto", "charging")
    await hass.warten()
    hass.zustand_aendern("sensor.wallbox_sitzung", "18.5", {"unit_of_measurement": "kWh"})
    hass.states.setzen("sensor.wallbox_zaehler", "1019.0", {"unit_of_measurement": "kWh"})
    hass.states.setzen("sensor.evcc_energie", "19.0", {"unit_of_measurement": "kWh"})
    hass.states.setzen("sensor.evcc_sonne", "50", {"unit_of_measurement": "%"})
    await datenstand(hass, 120, soc="70")
    assert "an der Wallbox seit" in zustand(hass).attributes["offen"]
    ha_attrappe.UHR.vor(minutes=10)
    hass.zustand_aendern("sensor.wallbox_auto", "complete")
    hass.zustand_aendern("sensor.wallbox_auto", "no car")
    await hass.warten()
    buch = datei_lesen(hass)
    assert len(buch["ladungen"]) == 1
    lad = buch["ladungen"][0]
    assert (lad["art"], lad["kwh"], lad["soc_vor"], lad["soc_nach"], lad["sonne_pct"]) == (
        "zuhause",
        19.0,
        40.0,
        70.0,
        50.0,
    )
    assert lad["netzpreis"] == pytest.approx(0.32)


async def test_wallbox_in_wh_und_als_binaersensor(hass: ha_attrappe.FakeHass) -> None:
    hass.states.setzen("binary_sensor.wallbox_steckt", "off")
    hass.states.setzen("sensor.wallbox_zaehler", "1000000", {"unit_of_measurement": "Wh"})
    hass.states.setzen("sensor.wallbox_sitzung", "0", {"unit_of_measurement": "Wh"})
    await mit_buch(hass, wb_auto="binary_sensor.wallbox_steckt")
    await datenstand(hass, 1, soc="50")
    hass.zustand_aendern("binary_sensor.wallbox_steckt", "on")
    await hass.warten()
    assert logik._Z["laden_h"]["z0"] == pytest.approx(1000.0)
    hass.zustand_aendern("sensor.wallbox_sitzung", "12000", {"unit_of_measurement": "Wh"})
    hass.states.setzen("sensor.wallbox_zaehler", "1012000", {"unit_of_measurement": "Wh"})
    hass.zustand_aendern("binary_sensor.wallbox_steckt", "off")
    await hass.warten()
    lad = datei_lesen(hass)["ladungen"][0]
    assert lad["kwh"] == pytest.approx(12.0)


async def test_ladung_unterwegs_und_preis_merken(hass: ha_attrappe.FakeHass) -> None:
    await mit_buch(hass)
    await datenstand(hass, 1)
    await datenstand(hass, 20, pm="On", odo="10040", soc="60", ort=(51.5, 9.6, []))
    await datenstand(hass, 30, pm="Off", odo="10080", soc="45", ort=(51.4, 9.5, []))
    await datenstand(hass, 10, gun="on", soc="50", cs="DC charging")
    await datenstand(hass, 30, gun="on", soc="80")
    await datenstand(hass, 5, gun="off", soc="80")
    buch = datei_lesen(hass)
    lad = [x for x in buch["ladungen"] if x["art"] == "unterwegs"]
    assert len(lad) == 1 and lad[0]["dc"] is True
    lid = lad[0]["id"]
    antwort = await dienst(
        hass, "aendern", art="ladung", id=lid, preis_kwh="0,59", preis_merken=True, ort_name="Schnelllader"
    )
    assert antwort == {"ok": True, "id": lid}
    buch = datei_lesen(hass)
    assert buch["orte"][0]["name"] == "Schnelllader" and buch["orte"][0]["preis_kwh"] == 0.59
    liste = await dienst(hass, "liste", monat="2026-11")
    l0 = [x for x in liste["ladungen"] if x["id"] == lid][0]
    assert l0["eur"] is not None and l0["eur"] > 0


async def test_tanken_und_verbrauch(hass: ha_attrappe.FakeHass) -> None:
    await mit_buch(hass)
    a = await dienst(hass, "tanken", datum="2026-11-01", km=50000, liter=40, preis_l=1.7, voll=True)
    assert a["ok"] is True
    b = await dienst(hass, "tanken", datum="2026-11-10", km=50500, liter=35, betrag=63, voll=True)
    assert b["ok"] is True and b["tankung"]["l100"] == pytest.approx(7.0)
    frage = await dienst(hass, "tanken", datum="2026-11-05", km=60000, liter=10)
    assert frage["ok"] is False and frage["frage"] is True and "Benziner" in frage["fehler"]
    ohne_preis = await dienst(hass, "tanken", datum="2026-11-20", km=51000, liter=30, trotzdem=True)
    t = [x for x in datei_lesen(hass)["tankungen"] if x["id"] == ohne_preis["id"]][0]
    assert t["preis_l"] == 1.75 and t["preis_quelle"] == "aktueller Benzinpreis"
    s = zustand(hass, "sensor.fahrtenbuch_benziner_verbrauch")
    assert float(s.state) > 0
    assert "Benziner" in zustand(hass).state


async def test_loeschen_ort_benennen_einstellungen(hass: ha_attrappe.FakeHass) -> None:
    await mit_buch(hass)
    ort = await dienst(hass, "ort_benennen", lat=51.0, lon=8.0, name="Oma", preis_kwh="0,3")
    assert ort["neu"] is True and ort["ort"]["preis_kwh"] == 0.3
    wieder = await dienst(hass, "ort_benennen", lat=51.0003, lon=8.0003, name="Oma Hilde")
    assert wieder["neu"] is False and wieder["ort"]["name"] == "Oma Hilde"
    e = await dienst(hass, "einstellungen", sonne_ct="10", ortpreis_key="ort:oma", ortpreis="")
    assert e["einstellungen"]["sonne_eur_kwh"] == 0.1
    assert "preis_kwh" not in datei_lesen(hass)["orte"][0]
    assert (await dienst(hass, "loeschen", art="ort", id="oma"))["ok"] is True
    assert (await dienst(hass, "loeschen", art="ort", id="oma"))["ok"] is False
    assert (await dienst(hass, "loeschen", art="quatsch", id="x"))["fehler"].startswith("Unbekannte Art")


async def test_adressen_ueber_openstreetmap(hass: ha_attrappe.FakeHass) -> None:
    await mit_buch(hass)
    ha_attrappe.SITZUNG.antworten.append(
        (200, json.dumps({"address": {"road": "Hauptstraße", "house_number": "1", "town": "Musterstadt"}}))
    )
    await dienst(hass, "einstellungen", adressen_osm=True)
    await datenstand(hass, 1)
    await datenstand(hass, 20, pm="On", odo="10010", soc="75", ort=(51.9, 9.9, []))
    await datenstand(hass, 10, pm="Off", odo="10020", soc="72", ort=(51.8, 9.8, []))
    aufruf = ha_attrappe.SITZUNG.aufrufe[-1]
    assert aufruf["params"]["lat"] == "51.80000" and "User-Agent" in aufruf["headers"]
    liste = await dienst(hass, "liste", monat="2026-11")
    assert liste["fahrten"][0]["nach"] == "Hauptstraße 1, Musterstadt"


async def test_erster_start_uebernimmt_verlauf(hass: ha_attrappe.FakeHass) -> None:
    def s(eid: str, wert: str, minuten: int, attrs: dict | None = None) -> ha_attrappe.State:
        t = ortszeit(22, 8) + timedelta(minutes=minuten)
        return ha_attrappe.State(eid, wert, attrs or {}, t.astimezone(ha_attrappe.UTC))

    daheim = {"latitude": HEIM[0], "longitude": HEIM[1], "in_zones": ["zone.home"]}
    weg = {"latitude": ARBEIT[0], "longitude": ARBEIT[1], "in_zones": ["zone.arbeit"]}
    v = ha_attrappe.VERLAUF.daten
    v[UPD] = [s(UPD, f"t{i}", m) for i, m in enumerate((0, 30, 60))]
    v["sensor.auto_km"] = [s("", "10000", 0), s("", "10010", 30), s("", "10030", 60)]
    v["sensor.auto_akku"] = [s("", "80", 0), s("", "78", 30), s("", "74", 60)]
    v["sensor.auto_zuendung"] = [s("", "Off", 0), s("", "On", 30), s("", "Off", 60)]
    v["device_tracker.auto"] = [
        s("", "home", 0, daheim),
        s("", "x", 30, {"latitude": 52.02, "longitude": 10.05}),
        s("", "x", 60, weg),
    ]
    # Zeitpunkte als echte ISO-Zeiten
    for st in v[UPD]:
        st.state = st.last_updated.isoformat()
    entry = await einrichten(hass)
    assert entry.runtime_data.status["import"] is True
    antwort = await dienst(hass, "liste")
    assert antwort["ok"] is False and "Verlauf" in antwort["fehler"]
    await hass.warten()
    assert entry.runtime_data.status["bereit"] is True
    buch = datei_lesen(hass)
    assert len(buch["fahrten"]) == 1 and buch["import_fertig"]
    assert ha_attrappe.VERLAUF.aufrufe[0]["significant_changes_only"] is False
    # Sicherung des Tages angelegt
    assert os.path.exists(hass.config.path("fahrtenbuch", "sicherung-2026-11-23.json"))


async def test_neu_aufbauen_behaelt_eigene_angaben(hass: ha_attrappe.FakeHass) -> None:
    buch = leeres_buch()
    buch["fahrten"] = [
        {
            "id": "f-20261122-0800",
            "t0": ortszeit(22, 8).isoformat(),
            "t1": ortszeit(22, 9).isoformat(),
            "odo0": 10000,
            "odo1": 10030,
            "soc0": 80,
            "soc1": 74,
            "von": {},
            "nach": {},
            "notiz": "Einkauf",
        },
        {
            "id": "f-20261001-0800",
            "t0": "2026-10-01T08:00:00+02:00",
            "t1": "2026-10-01T09:00:00+02:00",
            "odo0": 9000,
            "odo1": 9030,
            "soc0": 80,
            "soc1": 74,
            "von": {},
            "nach": {},
        },
    ]
    datei_schreiben(hass, "fahrtenbuch.json", buch)
    await einrichten(hass)
    ha_attrappe.VERLAUF.daten.clear()
    antwort = await dienst(hass, "neu_aufbauen", tage=10)
    assert antwort["ok"] is True and antwort["fahrten"] == 0
    ids = [f["id"] for f in datei_lesen(hass)["fahrten"]]
    assert ids == ["f-20261001-0800"]  # ältere Einträge bleiben, der neue Zeitraum ist leer


async def test_neu_aufbauen_fehler_stellt_alles_wieder_her(
    hass: ha_attrappe.FakeHass, monkeypatch: pytest.MonkeyPatch
) -> None:
    buch = leeres_buch()
    buch["fahrten"] = [{"id": "f-1", "t0": ortszeit(22, 8).isoformat(), "odo0": 1, "odo1": 5, "von": {}, "nach": {}}]
    datei_schreiben(hass, "fahrtenbuch.json", buch)
    await einrichten(hass)

    def kaputt(*_: object, **__: object) -> None:
        raise RuntimeError("Datenbank weg")

    monkeypatch.setattr(ha_attrappe.VERLAUF, "get_significant_states", kaputt)
    antwort = await dienst(hass, "neu_aufbauen", tage=10)
    assert antwort["ok"] is False and "Datenbank weg" in antwort["fehler"]
    assert [f["id"] for f in logik._DB["fahrten"]] == ["f-1"]


async def test_defekte_datei_laedt_sicherung(hass: ha_attrappe.FakeHass) -> None:
    sicherung = leeres_buch()
    sicherung["tankungen"] = [
        {"id": "t-1", "datum": "2026-11-01", "km": 1, "liter": 1, "preis_l": 1, "eur": 1, "voll": True}
    ]
    datei_schreiben(hass, "sicherung-2026-11-22.json", sicherung)
    datei_schreiben(hass, "fahrtenbuch.json", "{kaputt")
    entry = await einrichten(hass)
    assert entry.runtime_data.status["bereit"] is True
    assert len(datei_lesen(hass)["tankungen"]) == 1
    assert any(n.startswith("fahrtenbuch.json.defekt-") for n in os.listdir(hass.config.path("fahrtenbuch")))


async def test_status_und_unbekannter_dienst(hass: ha_attrappe.FakeHass) -> None:
    await mit_buch(hass)
    st = await dienst(hass, "status")
    assert st["status"]["bereit"] is True and st["anzahl"] == {"fahrten": 0, "ladungen": 0, "tankungen": 0}
    assert st["quellen"]["odo"] == "sensor.auto_km"
    aus = await dienst(hass, "ladebelege_suchen")
    assert aus["ok"] is False and "ausgeschaltet" in aus["fehler"]


async def test_entladen_meldet_alles_ab(hass: ha_attrappe.FakeHass) -> None:
    entry = await mit_buch(hass)
    assert hass.beobachter[UPD]
    await entry.entladen()
    assert all(not v for v in hass.beobachter.values())
    assert hass.zeitplan == [] and hass.extra_js == []


async def test_neustart_waehrend_einer_fahrt_schliesst_sie_gleich(hass: ha_attrappe.FakeHass) -> None:
    """Kam das Parken während des Neustarts, wird die Fahrt gleich nach dem Start abgeschlossen."""
    entry = await mit_buch(hass)
    await hass.spaeter_ausloesen()
    await datenstand(hass, 1)
    await datenstand(hass, 20, pm="On", odo="10030", soc="70", ort=(52.02, 10.05, []))
    assert logik._Z["fahrt"] is not None
    await entry.entladen()
    # Während des Neustarts: geparkt bei der Arbeit, Wallbox abgesteckt
    ha_attrappe.UHR.vor(minutes=10)
    for eid, wert in (("sensor.auto_zuendung", "Off"), ("sensor.auto_km", "10041"), ("sensor.auto_akku", "66")):
        hass.states.setzen(eid, wert)
    hass.states.setzen(
        "device_tracker.auto", "x", {"latitude": ARBEIT[0], "longitude": ARBEIT[1], "in_zones": ["zone.arbeit"]}
    )
    hass.states.setzen(UPD, ha_attrappe.UHR.utcnow().isoformat())
    hass.config_entries.liste.clear()
    await einrichten(hass)
    assert len([1 for _, aktion in hass.spaeter if getattr(aktion, "__name__", "") == "_mg_faellig"]) == 1
    await hass.spaeter_ausloesen()
    buch = datei_lesen(hass)
    assert len(buch["fahrten"]) == 1 and buch["fahrten"][0]["odo1"] == 10041
    assert logik._Z["fahrt"] is None
    # Unverändert nach einem weiteren Neustart: nichts doppelt
    await hass.config_entries.liste[0].entladen()
    hass.config_entries.liste.clear()
    await einrichten(hass)
    assert [aktion.__name__ for _, aktion in hass.spaeter] == ["_suche_faellig"]


async def test_neustart_mit_abgesteckter_wallbox_beendet_die_ladung(hass: ha_attrappe.FakeHass) -> None:
    entry = await mit_buch(hass)
    await hass.spaeter_ausloesen()
    await datenstand(hass, 1, soc="40")
    hass.zustand_aendern("sensor.wallbox_auto", "charging")
    await hass.warten()
    await entry.entladen()
    hass.states.setzen("sensor.wallbox_zaehler", "1012.0", {"unit_of_measurement": "kWh"})
    hass.states.setzen("sensor.wallbox_auto", "no car")
    hass.config_entries.liste.clear()
    await einrichten(hass)
    await hass.warten()
    lad = datei_lesen(hass)["ladungen"]
    assert len(lad) == 1 and lad[0]["kwh"] == 12.0
    assert logik._Z["laden_h"] is None
