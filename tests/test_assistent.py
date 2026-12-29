"""Entscheidungen für den peBs Assistent: Tankzahlungen laut Konto und Tankbelege ohne Tankung (alles erfunden)."""

from __future__ import annotations

import json
from typing import Any

import ha_attrappe
from conftest import datei_lesen, datei_schreiben, dienst, einrichten, leeres_buch
from test_tankbelege import BONS, E_BELEG, PDF, PaperlessEintrag, dok, dokumente

from custom_components.fahrtenbuch import konto

# ---------------------------------------------------------------- reine Logik


def zahlung(bid: str, datum: str, betrag: float, wer: str = "Musterstation", **mehr: Any) -> dict[str, Any]:
    return {"id": bid, "datum": datum, "betrag": -betrag, "gegenpartei": wer, "konto": "Giro", **mehr}


def tankung(datum: str, eur: float) -> dict[str, Any]:
    return {"id": f"t-{datum}", "datum": datum, "eur": eur, "km": 1000, "liter": 10}


def test_zahlung_mit_tankung_gilt_als_eingetragen() -> None:
    z = konto.zuordnen([zahlung("a", "2026-11-20", 64.23), zahlung("b", "2026-11-10", 50.0)],
                       [tankung("2026-11-22", 64.20)], [], [])
    assert [b["id"] for b in z["offen"]] == ["b"] and z["eingetragen"] == 1


def test_jede_tankung_deckt_nur_eine_zahlung() -> None:
    # zweimal 10,50 € (z. B. Waschanlage) und nur eine Tankung mit diesem Betrag
    z = konto.zuordnen([zahlung("a", "2026-11-20", 10.5), zahlung("b", "2026-11-21", 10.5)],
                       [tankung("2026-11-21", 10.5)], [], [])
    assert [b["id"] for b in z["offen"]] == ["a"]


def test_zu_weit_weg_oder_anderer_betrag_bleibt_offen() -> None:
    z = konto.zuordnen([zahlung("a", "2026-11-20", 64.23), zahlung("b", "2026-11-20", 70.0)],
                       [tankung("2026-11-24", 64.23), tankung("2026-11-20", 70.1)], [], [])
    assert [b["id"] for b in z["offen"]] == ["b", "a"]


def test_kleine_betraege_und_umbuchungen_nie() -> None:
    z = konto.zuordnen([zahlung("a", "2026-11-20", 9.99), zahlung("b", "2026-11-20", 40.0, umbuchung=True),
                        {"id": "c", "datum": "kaputt", "betrag": -40}, zahlung("d", "2026-11-20", -40.0)], [], [], [])
    assert z["offen"] == []


def test_verworfen_ueber_kennung_oder_pruefsumme() -> None:
    a, b = zahlung("a", "2026-11-20", 10.5), zahlung("b", "2026-11-21", 83.81, "Beispiel-Tank")
    weg = [{"id": "a", "schluessel": "", "zeit": ""},
           {"id": "alte-kennung", "schluessel": konto.schluessel({**b, "id": "egal"}), "zeit": ""}]
    z = konto.zuordnen([a, b, zahlung("c", "2026-11-22", 30.0)], [], [], weg)
    assert [x["id"] for x in z["offen"]] == ["c"] and [x["id"] for x in z["verworfen"]] == ["b", "a"]
    # Prüfsumme ohne Kontodaten im Klartext
    assert len(konto.schluessel(b)) == 16 and "83" not in konto.schluessel(b)


def test_zahlung_gehoert_zum_beleg() -> None:
    beleg = {"id": "b20261121-abc", "datum": "2026-11-21", "werte": {"betrag": 64.23, "datum": "2026-11-21"}}
    z = konto.zuordnen([zahlung("a", "2026-11-21", 64.23), zahlung("b", "2026-11-21", 20.0)], [], [beleg], [])
    assert [x["id"] for x in z["offen"]] == ["b"] and z["zu_belegen"]["b20261121-abc"]["id"] == "a"


def test_letzter_km() -> None:
    assert konto.letzter_km([{"km": 5}, {"km": 97205, "datum": "2026-12-02"}, {"km": "x"}]) == (97205, "2026-12-02")
    assert konto.letzter_km([]) is None


# ---------------------------------------------------------------- in Home Assistant

BUCHUNGEN = [
    zahlung("fg:1", "2026-11-21", 64.23, "Beispiel-Tankstelle Musterstadt"),
    zahlung("fg:2", "2026-11-19", 10.5, "Musterwaschanlage"),
    zahlung("fg:3", "2026-11-10", 50.0, "Musterstation"),
    zahlung("fg:4", "2026-11-05", 55.1, "Musterstation"),
]


def konto_anbieten(hass: ha_attrappe.FakeHass, buchungen: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    aufrufe: list[dict[str, Any]] = []

    async def buchungen_dienst(call: ha_attrappe.ServiceCall) -> dict[str, Any]:
        aufrufe.append(dict(call.data))
        kat = call.data.get("kategorie")
        return {"buchungen": [dict(b) for b in (BUCHUNGEN if buchungen is None else buchungen)]
                if kat == "Mobilität/Tanken" else []}

    hass.services.async_register("pebs_kontoauszuege", "buchungen", buchungen_dienst)
    return aufrufe


async def starten(hass: ha_attrappe.FakeHass, *, paperless: bool = False, tankungen: list[dict[str, Any]] | None = None
                  ) -> Any:
    if paperless:
        hass.config_entries.liste.append(PaperlessEintrag())
    buch = leeres_buch()
    buch["tankungen"] = tankungen or []
    datei_schreiben(hass, "fahrtenbuch.json", buch)
    entry = await einrichten(hass)
    return entry.runtime_data


async def test_ohne_kontoauszuege_keine_zahlungen(hass: ha_attrappe.FakeHass) -> None:
    await starten(hass)
    erg = await dienst(hass, "assistent_offen")
    assert erg["ok"] is True and erg["konto"] is False and erg["gruppen"] == []
    assert erg["anzahl"] == {"tankbelege": 0, "tankzahlungen": 0, "luecken": 0}


async def test_offene_zahlungen_verwerfen_und_wiederherstellen(hass: ha_attrappe.FakeHass) -> None:
    kern = await starten(hass, tankungen=[{"id": "t1", "datum": "2026-11-05", "km": 97000, "liter": 30.5,
                                           "preis_l": 1.8, "eur": 55.1, "voll": True}])
    aufrufe = konto_anbieten(hass)
    erg = await dienst(hass, "assistent_offen")
    assert erg["konto"] is True and erg["anzahl"]["tankzahlungen"] == 3
    gruppe = erg["gruppen"][0]
    assert gruppe["key"] == "tankzahlungen" and [e["id"] for e in gruppe["eintraege"]] == ["fg:1", "fg:2", "fg:3"]
    e = gruppe["eintraege"][0]
    assert e["betrag"] == 64.23 and e["titel"] == "Beispiel-Tankstelle Musterstadt" and e["datum"] == "2026-11-21"
    felder = {f["key"]: f for f in e["felder"]}
    assert felder["km"]["pflicht"] and felder["km"]["hinweis"] == "zuletzt 97.000 km am 05.11.2026"
    assert felder["betrag"]["wert"] == 64.23 and felder["datum"]["wert"] == "2026-11-21" and felder["voll"]["wert"] is True
    assert [a["key"] for a in e["aktionen"]] == ["eintragen", "verwerfen", "hochladen"]
    assert aufrufe[0]["kategorie"] == "Mobilität/Tanken" and aufrufe[0]["richtung"] == "aus" and aufrufe[0]["von"] == "2026-09-24"
    # Waschanlage verwerfen → weg, gemerkt nur mit Kennung und Prüfsumme
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id="fg:2", aktion="verwerfen")
    assert r["ok"] is True and "kein Tankbeleg" in r["text"]
    erg = await dienst(hass, "assistent_offen", mit_verworfen=True)
    assert erg["anzahl"]["tankzahlungen"] == 2 and erg["verworfen_anzahl"] == 1
    assert [e["id"] for e in erg["gruppen"][0]["verworfen"]] == ["fg:2"]
    gespeichert = json.dumps(datei_lesen(hass, "kontoabgleich.json"))
    assert "Musterwaschanlage" not in gespeichert and "10.5" not in gespeichert and "fg:2" in gespeichert
    # bleibt verworfen, auch mit neuer Kennung (gleicher Inhalt) und nach dem Neuladen der Datei
    neu = [dict(b) for b in BUCHUNGEN]
    neu[1]["id"] = "fg:22"
    konto_anbieten(hass, neu)
    kern.entscheidungen._bank = None
    kern.entscheidungen.verworfen = []
    await kern.entscheidungen.async_start()
    erg = await dienst(hass, "assistent_offen")
    assert erg["anzahl"]["tankzahlungen"] == 2
    # wiederherstellen
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id="fg:22", aktion="wiederherstellen")
    assert r["ok"] is True
    assert (await dienst(hass, "assistent_offen"))["anzahl"]["tankzahlungen"] == 3
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id="fg:22", aktion="wiederherstellen")
    assert r["ok"] is False


async def test_zahlung_als_tankung_eintragen(hass: ha_attrappe.FakeHass) -> None:
    await starten(hass, tankungen=[{"id": "t1", "datum": "2026-11-05", "km": 97000, "liter": 30.5, "preis_l": 1.8,
                                    "eur": 55.1, "voll": True}])
    konto_anbieten(hass)
    # Pflichtfelder
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id="fg:3", aktion="eintragen",
                     werte={"liter": 28.0})
    assert r["ok"] is False and "km-Stand" in r["fehler"]
    # km-Stand kleiner als vorher → Rückfrage, dann trotzdem
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id="fg:3", aktion="eintragen",
                     werte={"liter": 28.0, "km": 96000, "voll": False})
    assert r["ok"] is False and r["frage"] is True and "97.000" in r["fehler"]
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id="fg:3", aktion="eintragen",
                     werte={"liter": "28,0".replace(",", "."), "km": 97400, "voll": False})
    assert r["ok"] is True and r["text"].startswith("Tankung vom 10.11.2026 gespeichert") and "50,00 €" in r["text"]
    t = next(x for x in datei_lesen(hass)["tankungen"] if x["datum"] == "2026-11-10")
    assert t["eur"] == 50.0 and t["liter"] == 28.0 and t["km"] == 97400 and t["voll"] is False
    assert t["notiz"] == "Musterstation" and round(t["preis_l"], 3) == round(50 / 28, 3)
    erg = await dienst(hass, "assistent_offen")
    assert [e["id"] for e in erg["gruppen"][0]["eintraege"]] == ["fg:1", "fg:2"]
    # weg ist weg
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id="fg:999", aktion="verwerfen")
    assert r["ok"] is False and "60 Tagen" in r["fehler"]
    r = await dienst(hass, "assistent_entscheiden", gruppe="unbekannt", id="x", aktion="verwerfen")
    assert r["ok"] is False


async def test_tankbeleg_mit_passender_zahlung(hass: ha_attrappe.FakeHass) -> None:
    kern = await starten(hass, paperless=True)
    konto_anbieten(hass)
    tb = kern.tankbelege
    ha_attrappe.SITZUNG.antworten.extend(
        [dokumente(dok(500, "e-receipt", E_BELEG)), (200, PDF, {"Content-Type": "application/pdf"})]
    )
    assert (await tb.suchen())["vorgeschlagen"] == 1
    erg = await dienst(hass, "assistent_offen")
    belege = next(g for g in erg["gruppen"] if g["key"] == "tankbelege")
    zahlungen = next(g for g in erg["gruppen"] if g["key"] == "tankzahlungen")
    (e,) = belege["eintraege"]
    assert e["paperless_id"] == 500 and e["betrag"] == 64.23 and e["titel"] == "Shell"
    assert e["unter"] == "38,26 l · 1,699 €/l" and e["hinweis"].startswith("Passt zur Abbuchung vom 21.11.2026")
    assert e["datei"] == f"/api/fahrtenbuch/beleg/{e['id']}" and e["bild"] == ""  # PDF: kein Vorschaubild
    # die Zahlung des Belegs steht nicht noch einmal für sich da
    assert "fg:1" not in [x["id"] for x in zahlungen["eintraege"]] and erg["anzahl"] == {"tankbelege": 1, "tankzahlungen": 3, "luecken": 0}
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankbelege", id=e["id"], aktion="eintragen",
                     werte={"km": 97300})
    assert r["ok"] is True, r
    (t,) = datei_lesen(hass)["tankungen"]
    assert t["beleg"] == e["id"] and t["liter"] == 38.26 and t["eur"] == 64.23 and t["preis_l"] == 1.699
    assert t["notiz"] == "Shell" and t["datum"] == "2026-11-21"
    erg = await dienst(hass, "assistent_offen")
    assert erg["anzahl"] == {"tankbelege": 0, "tankzahlungen": 3, "luecken": 0}


async def test_tankbeleg_verwerfen_nimmt_die_zahlung_mit(hass: ha_attrappe.FakeHass) -> None:
    kern = await starten(hass, paperless=True)
    konto_anbieten(hass)
    ha_attrappe.SITZUNG.antworten.extend(
        [dokumente(dok(500, "e-receipt", E_BELEG)), (200, PDF, {"Content-Type": "application/pdf"})]
    )
    await kern.tankbelege.suchen()
    (e,) = next(g for g in (await dienst(hass, "assistent_offen"))["gruppen"] if g["key"] == "tankbelege")["eintraege"]
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankbelege", id=e["id"], aktion="verwerfen")
    assert r["ok"] is True and "Abbuchung" in r["text"]
    erg = await dienst(hass, "assistent_offen", mit_verworfen=True)
    assert erg["anzahl"] == {"tankbelege": 0, "tankzahlungen": 3, "luecken": 0} and erg["verworfen_anzahl"] == 1


async def test_nur_anzahl(hass: ha_attrappe.FakeHass) -> None:
    await starten(hass)
    konto_anbieten(hass)
    erg = await dienst(hass, "assistent_offen", nur_anzahl=True)
    assert "gruppen" not in erg and erg["anzahl"]["tankzahlungen"] == 4


async def test_kontoauszuege_antwortet_nicht(hass: ha_attrappe.FakeHass) -> None:
    async def kaputt(call: ha_attrappe.ServiceCall) -> dict[str, Any]:
        raise ha_attrappe.HomeAssistantError("noch nicht geladen")

    await starten(hass)
    hass.services.async_register("pebs_kontoauszuege", "buchungen", kaputt)
    erg = await dienst(hass, "assistent_offen")
    (g,) = erg["gruppen"]
    assert g["eintraege"] == [] and "antwortet gerade nicht" in g["fehler"]


# ---------------------------------------------------------------- ein Dokument erzwingen (vom peBs Assistent)


async def test_unleserlichen_beleg_erzwingen(hass: ha_attrappe.FakeHass) -> None:
    kern = await starten(hass, paperless=True)
    tb = kern.tankbelege
    unleserlich = "Tankstelle Muster\nSaeule 3 ...\nSumme ##,##"
    ha_attrappe.SITZUNG.antworten.append(dokumente(dok(700, "Tankquittung", unleserlich)))
    erg = await tb.suchen()
    assert erg["ergebnis"][0]["aktion"] == "kein Tankbeleg"
    ha_attrappe.SITZUNG.aufrufe.clear()
    ha_attrappe.SITZUNG.antworten.extend(
        [(200, json.dumps(dok(700, "Tankquittung", unleserlich))), (200, PDF, {"Content-Type": "application/pdf"})]
    )
    erg = await dienst(hass, "tankbelege_suchen", paperless_id=700, erzwingen=True)
    assert erg["ok"] is True and erg["ergebnis"][0]["aktion"] == "als Tankung vorgeschlagen"
    assert ha_attrappe.SITZUNG.aufrufe[0]["url"] == "https://dm.beispiel.de/api/documents/700/"
    (v,) = tb.vorschlaege()
    assert v["paperless_id"] == 700
    erg = await dienst(hass, "assistent_offen")
    (e,) = erg["gruppen"][0]["eintraege"]
    assert e["unter"].startswith("Werte nicht lesbar")
    # Suchstand unverändert, falsche Nummer abgelehnt, fehlendes Dokument gemeldet
    assert (await dienst(hass, "tankbelege_suchen", paperless_id="abc"))["ok"] is False
    ha_attrappe.SITZUNG.antworten.append((404, "Not found"))
    erg = await dienst(hass, "tankbelege_suchen", paperless_id=701, erzwingen=True)
    assert erg["ok"] is False and "701" in erg["fehler"]
    assert BONS  # Beispiele aus test_tankbelege


async def test_alter_beleg_wird_nicht_vorgeschlagen_nur_angehaengt(hass: ha_attrappe.FakeHass) -> None:
    """1.13.2: Ein Beleg, der älter als 60 Tage ist (z. B. aus dem Altbestand des peBs Assistent), wird keine neue
    Tankung – auch nicht erzwungen. Passt er zu einer Tankung ohne Beleg, hängt er trotzdem dort."""
    kern = await starten(hass, paperless=True)
    tb = kern.tankbelege
    alt = dok(800, "Tankquittung", E_BELEG.replace("21.11.26", "07.02.25").replace("21.11.2026", "07.02.2025"),
              created="2025-02-07")
    ha_attrappe.SITZUNG.antworten.append((200, json.dumps(alt)))
    erg = await dienst(hass, "tankbelege_suchen", paperless_id=800, erzwingen=True)
    assert erg["ok"] is True
    assert erg["ergebnis"][0]["aktion"] == "älter als 60 Tage (07.02.2025) – nicht als Tankung vorgeschlagen"
    assert tb.vorschlaege() == [] and 800 in tb.suche["geprueft"]
    # mit passender Tankung ohne Beleg (gleiche Liter, gleicher Tag) wird er angehängt
    await dienst(hass, "tanken", datum="2025-02-07", km=40000, liter=38.26, preis_l=1.699, betrag=64.23)
    ha_attrappe.SITZUNG.antworten.extend([(200, json.dumps(alt)), (200, PDF, {"Content-Type": "application/pdf"})])
    erg = await dienst(hass, "tankbelege_suchen", paperless_id=800, erzwingen=True)
    assert erg["ergebnis"][0]["aktion"] == "an die Tankung vom 07.02.2025 gehängt"
    assert tb.vorschlaege() == []
    # ein Beleg der letzten 60 Tage wird wie bisher vorgeschlagen
    ha_attrappe.SITZUNG.antworten.extend(
        [(200, json.dumps(dok(801, "Tankquittung", E_BELEG))), (200, PDF, {"Content-Type": "application/pdf"})]
    )
    erg = await dienst(hass, "tankbelege_suchen", paperless_id=801)
    assert erg["ergebnis"][0]["aktion"] == "als Tankung vorgeschlagen"


# ---------------------------------------------------------------- Regeln „kein Tankbeleg“


def test_regel_passt_und_vorschlag() -> None:
    regel = {"id": "r1", "wer": "Muster-Station", "bis": 15}
    assert konto.regel_passt(regel, zahlung("a", "2026-11-20", 10.5, "MUSTERSTATION 1234 Musterstadt"))
    assert not konto.regel_passt(regel, zahlung("b", "2026-11-20", 15.01, "Musterstation"))
    assert not konto.regel_passt(regel, zahlung("c", "2026-11-20", 10.5, "Beispiel-Tank"))
    assert not konto.regel_passt({"id": "x", "wer": "", "bis": 15}, zahlung("d", "2026-11-20", 10.5))
    assert konto.regel_bis([10.5, 11.25]) == 15 and konto.regel_bis([15.0]) == 20 and konto.regel_bis([29.0]) == 30
    offen = [zahlung("a", "2026-12-03", 10.5), zahlung("b", "2026-11-19", 11.25), zahlung("c", "2026-11-09", 64.23),
             zahlung("d", "2026-10-22", 12.0, "Beispiel-Tank")]
    (v,) = konto.regel_vorschlaege(offen, [], [])
    assert v["name"] == "Musterstation" and v["anzahl"] == 2 and v["bis"] == 15 and v["datum"] == "2026-12-03"
    assert konto.regel_vorschlaege(offen, [], ["musterstation"]) == []
    assert konto.regel_vorschlaege(offen, [{"id": "r", "wer": "musterstation", "bis": 5}], []) == []


def test_regel_beim_zuordnen() -> None:
    regel = {"id": "r1", "wer": "Musterstation", "bis": 15}
    buchungen = [zahlung("a", "2026-12-03", 10.5), zahlung("b", "2026-11-19", 11.25), zahlung("c", "2026-11-09", 64.23),
                 zahlung("d", "2026-11-05", 10.5)]
    z = konto.zuordnen(buchungen, [tankung("2026-11-05", 10.5)], [], [], [regel],
                       [{"id": "b", "schluessel": "", "zeit": ""}])
    # d hat eine Tankung (geht vor), b ist Ausnahme, a per Regel weg, c bleibt
    assert [x["id"] for x in z["offen"]] == ["b", "c"] and [x["id"] for x in z["verworfen"]] == ["a"]
    assert z["per_regel"]["a"]["id"] == "r1"


KLEIN = [
    zahlung("fg:11", "2026-12-03", 10.5), zahlung("fg:12", "2026-11-19", 11.25), zahlung("fg:13", "2026-10-23", 10.5),
    zahlung("fg:14", "2026-10-16", 10.5), zahlung("fg:15", "2026-10-15", 10.5),
    zahlung("fg:16", "2026-11-09", 64.23, "Beispiel-Tank"), zahlung("fg:17", "2026-10-22", 83.81, "Tankhof Muster"),
]


async def test_regel_vorschlagen_anlegen_ausnahme_loeschen(hass: ha_attrappe.FakeHass) -> None:
    kern = await starten(hass)
    konto_anbieten(hass, KLEIN)
    erg = await dienst(hass, "assistent_offen", mit_verworfen=True)
    (g,) = erg["gruppen"]
    v = g["eintraege"][0]
    assert v["art"] == "vorschlag" and v["id"] == "regel:musterstation" and v["betrag"] is None
    assert v["titel"] == "Regel für „Musterstation“?" and "5 kleine Zahlungen (10,50 € bis 11,25 €)" in v["unter"]
    felder = {f["key"]: f for f in v["felder"]}
    assert felder["wer"]["wert"] == "Musterstation" and felder["bis"]["wert"] == 15
    assert [a["key"] for a in v["aktionen"]] == ["regel", "regel_nein"]
    assert erg["anzahl"]["tankzahlungen"] == 7  # der Vorschlag ist keine Zahlung
    # Pflichtangaben und Obergrenze
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id=v["id"], aktion="regel",
                     werte={"wer": "M", "bis": 15})
    assert r["ok"] is False and "Empfänger" in r["fehler"]
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id=v["id"], aktion="regel",
                     werte={"wer": "Musterstation", "bis": 150})
    assert r["ok"] is False and "echte Tankungen" in r["fehler"]
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id=v["id"], aktion="regel",
                     werte={"wer": "Musterstation", "bis": 15})
    assert r["ok"] is True and "5 offene damit erledigt" in r["text"], r
    erg = await dienst(hass, "assistent_offen", mit_verworfen=True)
    (g,) = erg["gruppen"]
    assert [e["id"] for e in g["eintraege"]] == ["fg:16", "fg:17"] and erg["anzahl"]["tankzahlungen"] == 2
    regel, *weg = g["verworfen"]
    assert regel["art"] == "regel" and regel["titel"] == "Regel: „Musterstation“ bis 15,00 € ist kein Tankbeleg"
    assert regel["unter"].startswith("5 Zahlungen") and regel["aktionen"][0]["frage"]
    assert len(weg) == 5 and all("per Regel" in e["unter"] for e in weg)
    gespeichert = datei_lesen(hass, "kontoabgleich.json")
    assert gespeichert["regeln"][0]["wer"] == "Musterstation" and gespeichert["regeln"][0]["bis"] == 15
    # eine davon war doch eine Tankung: wiederherstellen → Ausnahme
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id="fg:12", aktion="wiederherstellen")
    assert r["ok"] is True and "Ausnahme" in r["text"]
    assert [e["id"] for e in (await dienst(hass, "assistent_offen"))["gruppen"][0]["eintraege"]] == [
        "fg:12", "fg:16", "fg:17"]
    # bleibt nach dem Neuladen
    kern.entscheidungen.regeln, kern.entscheidungen.ausnahmen = [], []
    await kern.entscheidungen.async_start()
    assert (await dienst(hass, "assistent_offen", nur_anzahl=True))["anzahl"]["tankzahlungen"] == 3
    # Regel löschen → alles wieder offen (die Ausnahme schadet nicht)
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id=regel["id"], aktion="regel_loeschen")
    assert r["ok"] is True
    erg = await dienst(hass, "assistent_offen")
    assert erg["anzahl"]["tankzahlungen"] == 7 and erg["gruppen"][0]["eintraege"][0]["id"] == "regel:musterstation"
    # Nein danke → kein Vorschlag mehr
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id="regel:musterstation",
                     aktion="regel_nein")
    assert r["ok"] is True
    erg = await dienst(hass, "assistent_offen")
    assert not any(e.get("art") == "vorschlag" for e in erg["gruppen"][0]["eintraege"])
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankzahlungen", id="regel-ist:gibtsnicht",
                     aktion="regel_loeschen")
    assert r["ok"] is False



async def test_dublette_melden_und_zurueckholen(hass: ha_attrappe.FakeHass) -> None:
    """1.17.0: zweiter Beleg zu einer Tankung mit Beleg – nur eine Meldung; zurückgeholt wird er ein eigener Eintrag."""
    kern = await starten(hass, paperless=True)
    tb = kern.tankbelege
    pdf = (200, PDF, {"Content-Type": "application/pdf"})
    await dienst(hass, "tanken", datum="2026-11-21", km=49000, liter=38.26, preis_l=1.7, betrag=65.04)
    ha_attrappe.SITZUNG.antworten.extend([dokumente(dok(500, "e-receipt", E_BELEG)), pdf])
    assert (await tb.suchen())["angehaengt"] == 1
    ha_attrappe.SITZUNG.antworten.append(dokumente(dok(600, "e-receipt", E_BELEG)))
    await tb.suchen()
    erg = await dienst(hass, "assistent_offen")
    assert [m["id"] for m in erg["meldungen"]] == ["600"] and erg["anzahl"]["tankbelege"] == 0
    assert "meldungen" not in await dienst(hass, "assistent_offen", nur_anzahl=True)
    ha_attrappe.SITZUNG.antworten.extend([(200, json.dumps(dok(600, "e-receipt", E_BELEG))), pdf])
    r = await dienst(hass, "assistent_entscheiden", gruppe="meldung", id="600", aktion="zurueck")
    assert r["ok"] is True, r
    erg = await dienst(hass, "assistent_offen")
    assert erg["meldungen"] == [] and erg["anzahl"]["tankbelege"] == 1
    assert "paar" not in erg["gruppen"][0]["eintraege"][0]


async def test_aehnliche_tankung_wird_gefragt(hass: ha_attrappe.FakeHass) -> None:
    """1.17.0: gleicher Betrag, andere Liter – „Ist das doppelt?“ mit beiden; „Ja“ hängt den Beleg an."""
    kern = await starten(hass, paperless=True)
    tb = kern.tankbelege
    await dienst(hass, "tanken", datum="2026-11-21", km=49000, liter=39.26, preis_l=1.636, betrag=64.23)
    ha_attrappe.SITZUNG.antworten.extend([dokumente(dok(500, "e-receipt", E_BELEG)),
                                          (200, PDF, {"Content-Type": "application/pdf"})])
    assert (await tb.suchen())["vorgeschlagen"] == 1
    (e,) = (await dienst(hass, "assistent_offen"))["gruppen"][0]["eintraege"]
    assert e["titel"].startswith("Ist das doppelt?") and len(e["paar"]) == 2 and e["aktionen"][0]["key"] == "ja"
    assert [a[0] for a in e["paar"][0]["angaben"] if a[2]] == ["Liter"]
    r = await dienst(hass, "assistent_entscheiden", gruppe="tankbelege", id=e["id"], aktion="ja")
    assert r["ok"] is True, r
    (t,) = datei_lesen(hass)["tankungen"]
    assert t["beleg"] == e["id"] and t["liter"] == 39.26
    assert (await dienst(hass, "assistent_offen"))["anzahl"]["tankbelege"] == 0
