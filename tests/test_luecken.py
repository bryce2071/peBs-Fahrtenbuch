"""Fehlt ein Tankbeleg? Liter passen nicht zu den Kilometern (ab 1.19.0, alles erfunden)."""

from __future__ import annotations

from typing import Any

import ha_attrappe
from conftest import datei_lesen, dienst
from test_assistent import konto_anbieten, starten, zahlung


def t(tid: str, datum: str, km: int, liter: float, preis: float = 1.8, voll: bool = True) -> dict[str, Any]:
    return {"id": tid, "datum": datum, "km": km, "liter": liter, "preis_l": preis, "eur": round(liter * preis, 2),
            "voll": voll}


# 500 km mit 40 l (8,0), dann 1.000 km mit 38 l (3,8): eine Tankung fehlt
BUCH = [t("t1", "2026-10-05", 50000, 30.0), t("t2", "2026-10-15", 50500, 40.0), t("t3", "2026-11-14", 51500, 38.0)]


def buch() -> list[dict[str, Any]]:
    return [dict(x) for x in BUCH]


async def liste(hass: ha_attrappe.FakeHass) -> dict[str, Any]:
    erg = await dienst(hass, "liste", monat="2026-11")
    return {**erg, "je": {x["id"]: x for x in erg["tankungen"]}}


async def luecken(hass: ha_attrappe.FakeHass) -> dict[str, Any]:
    erg = await dienst(hass, "assistent_offen", mit_verworfen=True)
    return next((g for g in erg["gruppen"] if g["key"] == "luecken"), {"eintraege": [], "verworfen": []})


async def test_auffaelliger_zeitraum_zaehlt_nicht(hass: ha_attrappe.FakeHass) -> None:
    await starten(hass, tankungen=buch())
    d = await liste(hass)
    assert d["je"]["t3"]["l100"] is None and d["je"]["t3"]["luecke"]["status"] == "offen"
    assert d["je"]["t3"]["luecke"]["fehlt"] == 42 and d["je"]["t2"]["l100"] == 8.0 and d["je"]["t2"]["luecke"] is None
    a = d["summe_gesamt"]["astra"]
    assert a["l100"] == 8.0 and a["km"] == 500 and a["luecken"] == 1 and a["luecken_km"] == 1000 and a["liter"] == 108.0


async def test_verworfene_abbuchung_nachtragen(hass: ha_attrappe.FakeHass) -> None:
    kern = await starten(hass, tankungen=buch())
    konto_anbieten(hass, [zahlung("fg:9", "2026-10-30", 72.0, "Beispiel-Tank"), zahlung("fg:8", "2026-10-30", 400.0)])
    await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id="fg:9", aktion="verwerfen")
    e = (await luecken(hass))["eintraege"][0]
    assert e["id"] == "t3" and e["aktionen"][0]["key"] == "zahlung:fg:9" and e["aktionen"][0]["haupt"]
    assert "zahlung:fg:8" not in [a["key"] for a in e["aktionen"]] and "verworfen" in e["hinweis"]
    r = await dienst(hass, "assistent_entscheiden", gruppe="luecken", id="t3", aktion="zahlung:fg:9")
    assert r["ok"] and "40,00 l" in r["text"] and "7,8 l/100 km" in r["text"]
    neu = next(x for x in datei_lesen(hass)["tankungen"] if x["id"] == r["id"])
    assert neu["voll"] is False and neu["km"] == 51000 and neu["km_geschaetzt"] and neu["geschaetzt"]
    d = await liste(hass)
    assert d["je"]["t3"]["l100"] == 7.8 and d["je"]["t3"]["km_seit"] == 1000 and d["je"][r["id"]]["km_seit"] is None
    assert (await luecken(hass))["eintraege"] == [] and kern.entscheidungen.verworfen == []
    # eine echte Tankung dazwischen fragt nicht wegen des geschätzten km-Stands
    r = await dienst(hass, "tanken", datum="2026-11-02", km=50900, liter=5, voll=False)
    assert r["ok"] is True


async def test_nicht_mitrechnen_stimmt_und_zurueck(hass: ha_attrappe.FakeHass) -> None:
    await starten(hass, tankungen=buch())
    assert (await dienst(hass, "assistent_entscheiden", gruppe="luecken", id="t3", aktion="aus"))["ok"]
    g = await luecken(hass)
    assert g["eintraege"] == [] and [x["id"] for x in g["verworfen"]] == ["t3"]
    assert (await liste(hass))["je"]["t3"]["luecke"]["status"] == "aus"
    assert (await dienst(hass, "assistent_entscheiden", gruppe="luecken", id="t3", aktion="neu"))["ok"]
    assert (await dienst(hass, "assistent_entscheiden", gruppe="luecken", id="t3", aktion="stimmt"))["ok"]
    assert (await liste(hass))["je"]["t3"]["l100"] == 3.8
    # Wahl gilt nur für genau diesen Zeitraum
    await dienst(hass, "tanken", id="t3", datum="2026-11-14", km=51600, liter=38, preis_l=1.8)
    assert (await liste(hass))["je"]["t3"]["luecke"]["status"] == "offen"


async def test_ohne_beleg_nachtragen(hass: ha_attrappe.FakeHass) -> None:
    await starten(hass, tankungen=buch())
    r = await dienst(hass, "assistent_entscheiden", gruppe="luecken", id="t3", aktion="nachtragen", werte={})
    assert r["ok"] is False and "Betrag oder die Liter" in r["fehler"]
    r = await dienst(hass, "assistent_entscheiden", gruppe="luecken", id="t3", aktion="nachtragen",
                     werte={"betrag": 9.0, "datum": "2026-10-20"})
    assert r["ok"] and "bleibt offen" in r["text"]
    r = await dienst(hass, "assistent_entscheiden", gruppe="luecken", id="t3", aktion="nachtragen",
                     werte={"liter": 40, "datum": "2026-12-20"})
    assert r["ok"] is False and "Datum" in r["fehler"]
    r = await dienst(hass, "assistent_entscheiden", gruppe="luecken", id="t3", aktion="nachtragen", werte={"liter": 40})
    assert r["ok"] and (await liste(hass))["je"]["t3"]["l100"] == 8.3


async def test_normale_schwankung_und_annahme(hass: ha_attrappe.FakeHass) -> None:
    # 6,0 statt 8,0 l/100 km (75 %) ist keine Lücke; ohne anderen Zeitraum und ohne Annahme wird nichts gefragt
    b = buch()
    b[2]["liter"] = 60.0
    await starten(hass, tankungen=b)
    assert (await luecken(hass))["eintraege"] == []


def test_nur_annahme() -> None:
    from custom_components.fahrtenbuch import logik
    alt = logik._DB
    logik._DB = {"tankungen": [BUCH[1], BUCH[2]]}
    try:
        assert logik._tankungen_auswerten()[-1]["l100"] == 3.8
        assert logik._tankungen_auswerten(8.0)[-1]["luecke"]["soll"] == 8.0
    finally:
        logik._DB = alt
