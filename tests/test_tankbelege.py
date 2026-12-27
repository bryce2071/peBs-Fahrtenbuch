"""Tankbelege: Werte aus Kassenbons lesen, Hochladen, Paperless-Ablauf, Speichern an der Tankung, Aufräumen."""

from __future__ import annotations

from datetime import date, timedelta
import json
import os
from typing import Any

import ha_attrappe
import pytest
from conftest import datei_lesen, datei_schreiben, dienst, einrichten, leeres_buch, zustand

from custom_components.fahrtenbuch import tankbelege, tankbelege_ablauf

HEUTE = date(2026, 11, 23)
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
TASK = "0f8fad5b-d9cb-469f-a165-70867728950e"

# ---------------------------------------------------------------- Kassenbons (so, wie die Texterkennung sie liefert)

BONS: dict[str, tuple[str, dict[str, Any]]] = {
    "aral": (
        """Aral Tankstelle
Inh. Max Mustermann
Hauptstr. 1
12345 Musterstadt
RECHNUNG
Säule Produkt
3 Super E10
16,81 l 1,969 EUR/l
33,10 EUR *A
Summe EUR 33,10
Gegeben girocard 33,10
MwSt A 19,00% Netto 27,82 MwSt 5,28 Brutto 33,10
22.11.2026 13:41 Beleg-Nr. 1234""",
        {"liter": 16.81, "preis_l": 1.969, "betrag": 33.10, "sicher": True, "datum": "2026-11-22", "tankstelle": "Aral"},
    ),
    "shell_mit_kaffee": (
        """Shell Station Baden-Baden
Saeule 5 Super FuelSave 95
16,81 Ltr x 1,969 EUR/Ltr 33,10 A
Kaffee gross 3,50 B
Total EUR 36,60
Kartenzahlung 36,60
22.11.26 13:41""",
        {"liter": 16.81, "preis_l": 1.969, "betrag": 33.10, "sicher": True, "datum": "2026-11-22", "tankstelle": "Shell"},
    ),
    "esso_ocr_fehler": (
        """ESSO Station
* Zapfsaeule 2 *
Super E10            33,10 EUR A
  16,81 1 x 1,969 EUR/1
GESAMT              33,10 EUR""",
        {"liter": 16.81, "preis_l": 1.969, "betrag": 33.10, "sicher": True, "tankstelle": "Esso"},
    ),
    "jet": (
        """JET Tankstelle
SUPER E5      P05  42,15 L
   1,799 EUR/L        75,83 A
SUMME EUR            75,83""",
        {"liter": 42.15, "preis_l": 1.799, "betrag": 75.83, "sicher": True, "tankstelle": "JET"},
    ),
    "punkt_statt_komma": (
        "ARAL\nSuper 95  16.81 l  1.969 EUR/l  33.10\nSUMME 33.10",
        {"liter": 16.81, "preis_l": 1.969, "betrag": 33.10, "sicher": True},
    ),
    "diesel_mit_adblue": (
        """bft Tankstelle
Diesel 45,20 l x 1,659 EUR/l 74,99 A
AdBlue 5,00 l x 0,999 EUR/l 5,00 A
Summe 79,99
Rabatt -0,05""",
        {"liter": 45.20, "preis_l": 1.659, "betrag": 74.99, "sicher": True, "tankstelle": "bft"},
    ),
    "preis_abgeschnitten": (
        "Tankautomat\nMenge: 16,81 l\nPreis/Liter: 1,96 9\nBetrag: 33,10 EUR",
        {"liter": 16.81, "preis_l": 1.969, "betrag": 33.10, "sicher": False, "berechnet": ["preis_l"]},
    ),
    "ohne_betrag": (
        "Westfalen\nLiter 16,81\nPreis 1,969",
        {"liter": 16.81, "preis_l": 1.969, "betrag": 33.10, "sicher": False, "berechnet": ["betrag"]},
    ),
    "shell_app_mit_rabatt": (
        """SHELL-STATION
Musterstadt Tankstellen GmbH
Beispielweg 1
12345 Musterstadt

Beleg-Nr. 1234/001/00001 21.11.26 13:35

*000004 Super FuelSave 95 65,00 EUR #A*
*Zp 05 38,26 l 1,699 EUR/l # *
ClubSmart Rabatt -0,77 EUR #A
0,02 EUR/Liter #

Gesamtbetrag 64,23 EUR

Typ Netto Mwst Brutto
A:19,00% 53,97 10,26 64,23
** Kundenbeleg **
Mobile Payment
21.11.2026 13:33:31
Betrag: EUR 64,23""",
        {"liter": 38.26, "preis_l": 1.699, "betrag": 64.23, "rabatt": 0.77, "sicher": True, "datum": "2026-11-21",
         "tankstelle": "Shell"},
    ),
    "rabatt_ohne_passende_summe": (
        "Aral\nSuper 95 16,81 l x 1,969 EUR/l 33,10\nRabatt -0,50\nSumme 33,10",
        {"liter": 16.81, "betrag": 33.10, "rabatt": None, "sicher": True},
    ),
    "produktseite_kein_beleg": (
        "POOL Total UV-C Klärer 40W Edelstahl\nInhalt 40,00 l\nPreis 289,00 EUR",
        {"liter": None, "preis_l": None, "betrag": None},
    ),
    "einkauf_ohne_kraftstoff": (
        "REWE Markt\nMilch 1,19\nBrot 2,49\nSumme 3,68",
        {"liter": None, "preis_l": None, "betrag": None, "sicher": False},
    ),
    "leer": ("", {"liter": None, "preis_l": None, "betrag": None, "datum": None, "tankstelle": None}),
    # Ab 1.13.1: keine Tankung ohne ausdrückliche Literangabe – auch wenn a × b = c aufgeht (alles frei erfunden)
    "lohnabrechnung_faktor_1": (
        """Musterfirma GmbH · Beispielweg 1 · 12345 Musterstadt
Verdienstabrechnung Oktober 2026
Bezeichnung                Menge     Faktor        Betrag
Gehalt                                          3.000,00
VWL Arbeitgeberanteil                              26,59
Stundenfaktor                        1,000
Gesamtbrutto                                    3.026,59
Lohnsteuer                                        412,33
VWL Überweisung                                    26,59
Auszahlungsbetrag                               2.023,45 EUR""",
        {"liter": None, "preis_l": None, "betrag": None, "sicher": False},
    ),
    "kassenbon_kg_x_preis": (
        (
            "Lidl sagt Danke\nBananen\n0,650 kg x 1,99 EUR/kg 1,29 A\nKartoffeln\n1,250 kg x 2,49 EUR/kg 3,11 A\n"
            "zu zahlen 4,40"
        ),
        {"sicher": False},
    ),
    "kassenbon_ohne_einheit": ("Musterladen\nKaese lose\n3,64 x 3,00 10,92 B\nSumme EUR 10,92", {"sicher": False}),
    "rechnung_menge": (
        "Pos. Artikel Menge Einzelpreis Gesamt\n1 Schrauben Menge 5,00 x 1,50 7,50\nSumme 7,50 EUR",
        {"sicher": False},
    ),
    "anzahl_eins": ("Antrag\nAnzahl 1,00 x 1,50 1,50\nBetrag 1,50 EUR", {"sicher": False}),
    "laden_kwh": ("Musterstrom mobility\nLadevorgang 23,45 kWh x 0,89 EUR/kWh 20,87 EUR\nSumme 20,87 EUR",
                  {"sicher": False}),
    "stundenzettel": ("Stundenzettel\nMontag 8,00 h x 1,250 10,00\nSumme 10,00 EUR", {"sicher": False}),
    "liter_gleich_betrag_kein_preis": ("Musterbeleg\nMenge 75,83 l\nBetrag 75,83 EUR",
                                       {"liter": None, "preis_l": None, "betrag": None, "sicher": False}),
    # … mit „l“ und „€/l“ zählt auch ein Literpreis von genau 1,000 (Autogas)
    "autogas_genau_1_euro": (
        "Autogas Musterstadt\nAutogas 30,00 l x 1,000 EUR/l 30,00\nSumme EUR 30,00",
        {"liter": 30.0, "preis_l": 1.0, "betrag": 30.0, "sicher": True},
    ),
    "preis_je_liter_davor": (
        "Tankautomat\nSuper E10 16,81\nPreis/Liter 1,969\nBetrag 33,10 EUR",
        {"liter": 16.81, "preis_l": 1.969, "betrag": 33.10, "sicher": True},
    ),
}


@pytest.mark.parametrize("name", list(BONS))
def test_werte_lesen(name: str) -> None:
    text, erwartet = BONS[name]
    werte = tankbelege.werte_lesen(text, HEUTE)
    for k, v in erwartet.items():
        assert werte[k] == (pytest.approx(v) if isinstance(v, float) else v), (name, k, werte)


def test_datum_nur_plausibel() -> None:
    assert tankbelege.werte_lesen("Super 1,00 l\n31.12.2019", HEUTE)["datum"] is None
    assert tankbelege.werte_lesen("Super 1,00 l\n24.11.2026", HEUTE)["datum"] == "2026-11-24"
    assert tankbelege.werte_lesen("Super 1,00 l\n25.11.2026", HEUTE)["datum"] is None


def test_werte_gefunden() -> None:
    assert tankbelege.werte_gefunden({"liter": 16.8}) is True
    assert tankbelege.werte_gefunden({"liter": None, "betrag": None}) is False
    assert tankbelege.werte_gefunden(None) is False


def test_dateiart_und_kennung() -> None:
    assert tankbelege.typ_aus_inhalt(JPEG) == "image/jpeg"
    assert tankbelege.typ_aus_inhalt(b"%PDF-1.7 ...") == "application/pdf"
    assert tankbelege.typ_aus_inhalt(b"\x89PNG\r\n\x1a\n....") == "image/png"
    assert tankbelege.typ_aus_inhalt(b"\x00\x00\x00\x18ftypheic....") == "image/heic"
    assert tankbelege.typ_aus_inhalt(b"hallo") is None
    assert tankbelege.ID_RE.match("b20261123090000-0a1b2c")
    assert not tankbelege.ID_RE.match("../fahrtenbuch.json")


# ---------------------------------------------------------------- Antworten von Paperless


def test_task_id_aus_antwort() -> None:
    assert tankbelege.task_id_aus(json.dumps(TASK)) == TASK
    assert tankbelege.task_id_aus(json.dumps({"task_id": TASK})) == TASK
    assert tankbelege.task_id_aus("<html>Fehler</html>") is None


def test_task_auswerten_api_10_und_9() -> None:
    v10 = {"count": 1, "results": [{"task_id": TASK, "status": "success", "result_data": {"document_id": 412},
                                    "related_document_ids": [412]}]}
    assert tankbelege.task_auswerten(v10, TASK) == {"status": "fertig", "dokument": 412, "doppelt": False}
    v9 = [{"task_id": TASK, "status": "SUCCESS", "result": "Success. New document id 77 created",
           "related_document": "77"}]
    assert tankbelege.task_auswerten(v9, TASK)["dokument"] == 77
    laeuft = {"count": 1, "results": [{"task_id": TASK, "status": "started"}]}
    assert tankbelege.task_auswerten(laeuft, TASK) == {"status": "laeuft"}
    assert tankbelege.task_auswerten({"count": 0, "results": []}, TASK) == {"status": "laeuft"}
    doppelt10 = {"results": [{"task_id": TASK, "status": "failure", "result_data": {"duplicate_of": 300},
                              "related_document_ids": [300]}]}
    assert tankbelege.task_auswerten(doppelt10, TASK) == {"status": "fertig", "dokument": 300, "doppelt": True}
    doppelt9 = [{"task_id": TASK, "status": "FAILURE", "result": "Not consuming: It is a duplicate of document #12"}]
    assert tankbelege.task_auswerten(doppelt9, TASK)["dokument"] == 12
    kaputt = {"results": [{"task_id": TASK, "status": "failure", "result_data": {"error_message": "OCR kaputt"}}]}
    assert tankbelege.task_auswerten(kaputt, TASK) == {"status": "fehler", "fehler": "OCR kaputt"}


def test_http_fehler_verstaendlich() -> None:
    assert "Token" in tankbelege.http_fehler(401, "")
    assert "darf keine Dokumente" in tankbelege.http_fehler(403, "Insufficient permissions")
    assert "HTTP 500" in tankbelege.http_fehler(500, "<b>Server Error</b>")


# ---------------------------------------------------------------- Ablauf in Home Assistant


class PaperlessEintrag:
    domain = "paperless_ngx"
    entry_id = "pl1"
    title = "Paperless"
    state = ha_attrappe.ConfigEntryState.LOADED
    disabled_by = None
    data = {"url": "https://dm.beispiel.de/", "api_key": "geheim", "verify_ssl": True}


@pytest.fixture(autouse=True)
def _schnell(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tankbelege_ablauf, "PAPERLESS_ABSTAND_S", 0)


async def starten(hass: ha_attrappe.FakeHass, paperless: bool = True) -> Any:
    if paperless:
        hass.config_entries.liste.append(PaperlessEintrag())
    datei_schreiben(hass, "fahrtenbuch.json", leeres_buch())
    entry = await einrichten(hass)
    tb = entry.runtime_data.tankbelege
    tb.abstand_s = 0
    return tb


def paperless_antworten(*, inhalt: str, doppelt: bool = False) -> None:
    ergebnis = {"duplicate_of": 300} if doppelt else {"document_id": 412}
    ha_attrappe.SITZUNG.antworten.extend(
        [
            (200, json.dumps(TASK)),
            (200, json.dumps({"count": 1, "results": [{"task_id": TASK, "status": "started"}]})),
            (
                200,
                json.dumps(
                    {"count": 1, "results": [{"task_id": TASK, "status": "failure" if doppelt else "success",
                                              "result_data": ergebnis}]}
                ),
            ),
            (200, json.dumps({"id": 300 if doppelt else 412, "title": "Tankbeleg", "content": inhalt})),
        ]
    )


async def test_ohne_paperless_nur_gespeichert(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass, paperless=False)
    erg = await tb.hochladen(JPEG, "image/jpeg", "IMG_1.jpg", "2026-11-22")
    assert erg["ok"] is True
    b = erg["beleg"]
    assert b["status"] == "lokal" and b["typ"] == "image/jpeg" and b["datum"] == "2026-11-22"
    pfad, typ, name = tb.datei(b["id"])
    assert os.path.isfile(pfad) and typ == "image/jpeg" and name == "tankbeleg-2026-11-22.jpg"
    assert ha_attrappe.SITZUNG.aufrufe == []
    gespeichert = datei_lesen(hass, "tankbelege.json")["belege"][b["id"]]
    assert gespeichert["status"] == "lokal" and gespeichert["datei"].endswith(".jpg")
    liste = await dienst(hass, "liste")
    assert liste["tankbelege"] == {"paperless": False, "vorschlaege": []}


async def test_falsche_dateien_abgelehnt(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass, paperless=False)
    assert (await tb.hochladen(b"", "image/jpeg", "", ""))["ok"] is False
    assert "Foto" in (await tb.hochladen(b"MZ\x90\x00", "application/x-msdownload", "x.exe", ""))["fehler"]
    gross = b"%PDF" + b"0" * (tankbelege_ablauf.TANKBELEG_MAX_BYTES + 1)
    assert "zu groß" in (await tb.hochladen(gross, "application/pdf", "a.pdf", ""))["fehler"]
    # Dateiart ohne Angabe des Browsers an den ersten Bytes erkannt
    assert (await tb.hochladen(JPEG, "", "foto", ""))["beleg"]["typ"] == "image/jpeg"


async def test_paperless_liest_den_beleg(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass)
    paperless_antworten(inhalt=BONS["aral"][0])
    erg = await tb.hochladen(JPEG, "image/jpeg", "IMG_1.jpg", "2026-11-22")
    assert erg["beleg"]["status"] == "senden"
    await hass.warten()
    st = tb.stand(erg["beleg"]["id"])
    assert st["status"] == "fertig" and st["paperless_id"] == 412 and st["fehler"] == ""
    assert st["werte"]["liter"] == 16.81 and st["werte"]["betrag"] == 33.10 and st["werte"]["sicher"] is True
    assert st["paperless_link"] == "https://dm.beispiel.de/documents/412/details"
    hoch, aufgabe1, aufgabe2, dokument = ha_attrappe.SITZUNG.aufrufe
    assert hoch["url"] == "https://dm.beispiel.de/api/documents/post_document/"
    assert hoch["headers"]["Authorization"] == "Token geheim"
    form = hoch["data"]
    assert form.feld("document")["wert"] == JPEG and form.feld("document")["content_type"] == "image/jpeg"
    assert form.feld("title")["wert"] == "Tankbeleg Benziner 22.11.2026"
    assert form.feld("created")["wert"] == "2026-11-22T12:00:00"
    assert aufgabe1["params"] == {"task_id": TASK} and aufgabe1["url"].endswith("/api/tasks/")
    assert dokument["url"] == "https://dm.beispiel.de/api/documents/412/"
    liste = await dienst(hass, "liste")
    assert liste["tankbelege"]["paperless"] is True


async def test_paperless_kennt_den_beleg_schon(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass)
    paperless_antworten(inhalt=BONS["jet"][0], doppelt=True)
    erg = await tb.hochladen(JPEG, "image/jpeg", "", "2026-11-22")
    await hass.warten()
    st = tb.stand(erg["beleg"]["id"])
    assert st["status"] == "fertig" and st["paperless_id"] == 300 and st["doppelt"] is True
    assert st["werte"]["liter"] == 42.15


async def test_paperless_lehnt_ab(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass)
    ha_attrappe.SITZUNG.antworten.append((403, "Insufficient permissions"))
    erg = await tb.hochladen(JPEG, "image/jpeg", "", "")
    await hass.warten()
    st = tb.stand(erg["beleg"]["id"])
    assert st["status"] == "fehler" and "darf keine Dokumente hochladen" in st["fehler"]
    assert os.path.isfile(tb.datei(erg["beleg"]["id"])[0])


async def test_paperless_nicht_erreichbar(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass)
    ha_attrappe.SITZUNG.antworten.append(ha_attrappe.ClientConnectorError("kein Netz"))
    erg = await tb.hochladen(JPEG, "image/jpeg", "", "")
    await hass.warten()
    assert "nicht erreichbar" in tb.stand(erg["beleg"]["id"])["fehler"]


async def test_paperless_braucht_zu_lange(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass)
    tb.warten_s = -1
    ha_attrappe.SITZUNG.antworten.extend(
        [(200, json.dumps(TASK)), (200, json.dumps({"count": 1, "results": [{"task_id": TASK, "status": "pending"}]}))]
    )
    erg = await tb.hochladen(JPEG, "image/jpeg", "", "")
    await hass.warten()
    st = tb.stand(erg["beleg"]["id"])
    assert st["status"] == "fehler" and "trotzdem gespeichert" in st["fehler"]


async def test_lauf_geht_nach_neustart_weiter(hass: ha_attrappe.FakeHass) -> None:
    bid = "b20261123085000-abcdef"
    os.makedirs(hass.config.path("fahrtenbuch", "belege"), exist_ok=True)
    with open(hass.config.path("fahrtenbuch", "belege", bid + ".jpg"), "wb") as datei:
        datei.write(JPEG)
    datei_schreiben(
        hass,
        "tankbelege.json",
        {"version": 1, "belege": {bid: {"datei": bid + ".jpg", "typ": "image/jpeg", "datum": "2026-11-23",
                                         "erstellt": "2026-11-23T08:50:00+01:00", "status": "lesen", "task": TASK}}},
    )
    ha_attrappe.SITZUNG.antworten.extend(
        [
            (200, json.dumps({"count": 1, "results": [{"task_id": TASK, "status": "success",
                                                        "result_data": {"document_id": 9}}]})),
            (200, json.dumps({"id": 9, "content": BONS["aral"][0]})),
        ]
    )
    tb = await starten(hass)
    await hass.warten()
    assert tb.stand(bid)["status"] == "fertig" and tb.stand(bid)["paperless_id"] == 9
    assert not any(a["url"].endswith("post_document/") for a in ha_attrappe.SITZUNG.aufrufe)


async def test_beleg_an_tankung_und_wieder_ab(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass, paperless=False)
    bid = (await tb.hochladen(JPEG, "image/jpeg", "", "2026-11-22"))["beleg"]["id"]
    neu = await dienst(hass, "tanken", datum="2026-11-22", km=50000, liter=16.81, preis_l=1.969, betrag=33.1,
                       beleg=bid)
    assert neu["ok"] is True and neu["tankung"]["beleg"] == bid
    assert datei_lesen(hass)["tankungen"][0]["beleg"] == bid
    # ohne Feld bleibt der Beleg, mit "" geht er ab
    await dienst(hass, "tanken", id=neu["id"], datum="2026-11-22", km=50001, liter=16.81)
    assert datei_lesen(hass)["tankungen"][0]["beleg"] == bid
    await dienst(hass, "tanken", id=neu["id"], datum="2026-11-22", km=50001, liter=16.81, beleg="")
    assert "beleg" not in datei_lesen(hass)["tankungen"][0]
    falsch = await dienst(hass, "tanken", datum="2026-11-22", km=50002, liter=10, beleg="b20261122000000-000000")
    assert falsch["ok"] is False and "Beleg" in falsch["fehler"]
    unsinn = await dienst(hass, "tanken", datum="2026-11-22", km=50002, liter=10, beleg="../../secrets.yaml")
    assert unsinn["ok"] is False


async def test_aufraeumen_verworfene_und_sehr_alte_belege(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass, paperless=False)
    frei = (await tb.hochladen(JPEG, "image/jpeg", "", ""))["beleg"]["id"]
    benutzt = (await tb.hochladen(JPEG, "image/jpeg", "", ""))["beleg"]["id"]
    weg = (await tb.hochladen(JPEG, "image/jpeg", "", ""))["beleg"]["id"]
    await dienst(hass, "tanken", datum="2026-11-22", km=50000, liter=16.81, beleg=benutzt)
    pfad_weg = tb.datei(weg)[0]
    erg = await dienst(hass, "tankbelege_verwerfen", id=f"{weg},{benutzt}")
    # nur Belege ohne Tankung lassen sich verwerfen
    assert erg["verworfen"] == [weg]
    assert tb.stand(weg) is None and not os.path.exists(pfad_frei := pfad_weg)
    assert weg not in datei_lesen(hass, "tankbelege.json")["belege"] and not os.path.exists(pfad_frei)
    ha_attrappe.UHR.vor(days=2)
    await tb.hochladen(JPEG, "image/jpeg", "", "")
    # ohne Tankung bleibt ein Beleg als Vorschlag erhalten …
    assert tb.stand(frei) is not None and tb.stand(benutzt) is not None
    ha_attrappe.UHR.vor(days=59)
    await tb.hochladen(JPEG, "image/jpeg", "", "")
    # … aber höchstens 60 Tage
    assert tb.stand(frei) is None and tb.stand(benutzt) is not None


# ---------------------------------------------------------------- HTTP-Schnittstelle


class Feld:
    def __init__(self, inhalt: bytes, typ: str, name: str) -> None:
        import io  # noqa: PLC0415

        self.file = io.BytesIO(inhalt)
        self.content_type = typ
        self.filename = name


class Anfrage:
    def __init__(self, daten: dict[str, Any]) -> None:
        self._daten = daten

    async def post(self) -> dict[str, Any]:
        return self._daten


async def test_ansichten(hass: ha_attrappe.FakeHass) -> None:
    await starten(hass, paperless=False)
    ansichten = {a.name: a for a in hass.http.ansichten}
    assert set(ansichten) == {"api:fahrtenbuch:tankbeleg", "api:fahrtenbuch:tankbeleg:datei",
                              "api:fahrtenbuch:tankbeleg:stand"}
    assert all(a.requires_auth for a in ansichten.values())
    hoch = await ansichten["api:fahrtenbuch:tankbeleg"].post(
        Anfrage({"datei": Feld(JPEG, "image/jpeg", "IMG.jpg"), "datum": "2026-11-22"})
    )
    assert hoch.status == 200 and hoch.body["ok"] is True
    bid = hoch.body["beleg"]["id"]
    datei = await ansichten["api:fahrtenbuch:tankbeleg:datei"].get(None, bid)
    assert datei.status == 200 and datei.pfad.endswith(bid + ".jpg")
    assert datei.headers["Content-Type"] == "image/jpeg"
    assert (await ansichten["api:fahrtenbuch:tankbeleg:datei"].get(None, "../fahrtenbuch.json")).status == 404
    stand = await ansichten["api:fahrtenbuch:tankbeleg:stand"].get(None, bid)
    assert stand.body == {"ok": True, "beleg": hoch.body["beleg"]}
    leer = await ansichten["api:fahrtenbuch:tankbeleg"].post(Anfrage({"datum": "2026-11-22"}))
    assert leer.status == 400 and leer.body["ok"] is False


# ---------------------------------------------------------------- Dienst zum Testen


async def test_tankbelege_erkunden(hass: ha_attrappe.FakeHass) -> None:
    await starten(hass)
    ha_attrappe.SITZUNG.antworten.append(
        (200, json.dumps({"count": 2, "results": [{"id": 1, "title": "Aral", "created": "2026-11-22",
                                                  "content": BONS["aral"][0]},
                                                 {"id": 2, "title": "Rewe", "content": BONS["einkauf_ohne_kraftstoff"][0]}]}))
    )
    erg = await dienst(hass, "tankbelege_erkunden", max_n=3)
    assert erg["ok"] is True and erg["treffer"] == 2
    assert erg["belege"][0]["werte"]["betrag"] == 33.10 and "text" not in erg["belege"][0]
    assert erg["belege"][1]["werte"]["liter"] is None
    aufruf = ha_attrappe.SITZUNG.aufrufe[-1]
    assert aufruf["params"]["page_size"] == "3" and "diesel" in aufruf["params"]["query"]
    ha_attrappe.SITZUNG.antworten.append((200, json.dumps({"count": 0, "results": []})))
    assert (await dienst(hass, "tankbelege_erkunden", suche="Aral", mit_text=True))["belege"] == []


async def test_tankbelege_erkunden_ohne_paperless(hass: ha_attrappe.FakeHass) -> None:
    await starten(hass, paperless=False)
    erg = await dienst(hass, "tankbelege_erkunden")
    assert erg["ok"] is False and "Paperless-ngx" in erg["fehler"]


def test_jetzt_heute_passt_zum_test() -> None:
    # die Uhr der Tests steht auf dem 23.11.2026
    assert ha_attrappe.UHR.now().date() == HEUTE
    assert HEUTE - timedelta(days=1) == date(2026, 11, 22)


# ---------------------------------------------------------------- Neue Tankbelege in Paperless finden

E_BELEG = BONS["shell_app_mit_rabatt"][0]
PDF = b"%PDF-1.7\n" + b"0" * 64


def dokumente(*docs: dict[str, Any]) -> tuple[int, str]:
    return (200, json.dumps({"count": len(docs), "next": None, "results": list(docs)}))


def dok(pid: int, titel: str, inhalt: str, created: str = "2026-11-21") -> dict[str, Any]:
    return {"id": pid, "title": titel, "created": created, "added": "2026-11-21T14:00:00+01:00", "content": inhalt}


async def test_neuer_beleg_aus_paperless_wird_vorgeschlagen(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass)
    await hass.spaeter_ausloesen()  # erste Suche nach dem Start, noch ohne Dokumente
    ha_attrappe.SITZUNG.aufrufe.clear()
    tb.suche["seit"] = ""
    ha_attrappe.SITZUNG.antworten.extend(
        [
            dokumente(
                dok(500, "e-receipt", E_BELEG),
                dok(501, "Stromrechnung", "Abschlag 120,00 EUR"),
                dok(502, "Tankbeleg Benziner 20.11.2026", BONS["aral"][0]),
            ),
            (200, PDF, {"Content-Type": "application/pdf"}),
        ]
    )
    erg = await dienst(hass, "tankbelege_suchen")
    assert erg["ok"] is True and erg["vorgeschlagen"] == 1 and erg["angehaengt"] == 0 and erg["tage"] == 14
    assert [e["aktion"] for e in erg["ergebnis"]] == ["als Tankung vorgeschlagen", "kein Tankbeleg", "selbst hochgeladen"]
    liste_aufruf, download = ha_attrappe.SITZUNG.aufrufe
    assert liste_aufruf["params"]["added__gt"].startswith("2026-11-09") and liste_aufruf["params"]["ordering"] == "added"
    assert download["url"] == "https://dm.beispiel.de/api/documents/500/download/"
    v = (await dienst(hass, "liste"))["tankbelege"]["vorschlaege"]
    assert len(v) == 1 and v[0]["quelle"] == "paperless" and v[0]["typ"] == "application/pdf"
    assert v[0]["datum"] == "2026-11-21" and v[0]["werte"]["betrag"] == 64.23 and v[0]["paperless_id"] == 500
    assert zustand(hass).attributes["tankbelege_neu"] == 1
    with open(tb.datei(v[0]["id"])[0], "rb") as datei:
        assert datei.read() == PDF
    # Eintragen: Tankung mit dem Beleg speichern → kein Vorschlag mehr
    neu = await dienst(hass, "tanken", datum="2026-11-21", km=50000, liter=38.26, preis_l=1.699, betrag=64.23,
                       beleg=v[0]["id"])
    assert neu["ok"] is True
    assert (await dienst(hass, "liste"))["tankbelege"]["vorschlaege"] == []
    assert zustand(hass).attributes["tankbelege_neu"] == 0
    # Nächste Suche: nur noch 3 Tage zurück, nichts doppelt
    ha_attrappe.SITZUNG.aufrufe.clear()
    ha_attrappe.SITZUNG.antworten.append(dokumente(dok(500, "e-receipt", E_BELEG), dok(501, "Stromrechnung", "x")))
    erg = await dienst(hass, "tankbelege_suchen")
    assert erg["tage"] == 3 and erg["vorgeschlagen"] == 0
    assert [e["aktion"] for e in erg["ergebnis"]] == ["schon im Fahrtenbuch", "schon geprüft"]
    assert len(ha_attrappe.SITZUNG.aufrufe) == 1


async def test_lohnabrechnung_und_kassenbon_sind_keine_tankbelege(hass: ha_attrappe.FakeHass) -> None:
    """1.13.1: Ein Faktor 1,000 mit einem doppelt genannten Betrag oder „kg x €/kg“ ergibt keinen Vorschlag mehr."""
    tb = await starten(hass)
    await hass.spaeter_ausloesen()
    ha_attrappe.SITZUNG.aufrufe.clear()
    ha_attrappe.SITZUNG.antworten.append(
        dokumente(
            dok(800, "Verdienstabrechnung Oktober 2026", BONS["lohnabrechnung_faktor_1"][0]),
            dok(801, "Kassenbon Musterladen", BONS["kassenbon_kg_x_preis"][0]),
        )
    )
    erg = await dienst(hass, "tankbelege_suchen")
    assert erg["ok"] is True and erg["vorgeschlagen"] == 0
    assert [e["aktion"] for e in erg["ergebnis"]] == ["kein Tankbeleg", "kein Tankbeleg"]
    assert len(ha_attrappe.SITZUNG.aufrufe) == 1  # nichts heruntergeladen
    assert tb.vorschlaege() == [] and {800, 801} <= set(tb.suche["geprueft"])


async def test_beleg_aus_paperless_an_vorhandene_tankung(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass)
    await dienst(hass, "tanken", datum="2026-11-22", km=50000, liter=38.26, preis_l=1.699, betrag=65.0)
    await dienst(hass, "tanken", datum="2026-11-21", km=49000, liter=38.26, preis_l=1.7, betrag=65.04)
    version = zustand(hass).attributes["version"]
    ha_attrappe.SITZUNG.antworten.extend(
        [dokumente(dok(500, "e-receipt", E_BELEG)), (200, PDF, {"Content-Type": "application/pdf"})]
    )
    erg = await tb.suchen()
    assert erg["angehaengt"] == 1 and erg["ergebnis"][0]["aktion"] == "an die Tankung vom 21.11.2026 gehängt"
    tankungen = {t["datum"]: t for t in datei_lesen(hass)["tankungen"]}
    assert tankungen["2026-11-21"]["beleg"] and "beleg" not in tankungen["2026-11-22"]
    # Werte der Tankung bleiben, wie sie sind
    assert tankungen["2026-11-21"]["eur"] == 65.04
    assert zustand(hass).attributes["version"] > version and zustand(hass).attributes["tankbelege_neu"] == 0
    # Hat die Tankung schon einen Beleg, kommt kein zweiter dazu
    ha_attrappe.SITZUNG.antworten.append(dokumente(dok(600, "e-receipt", E_BELEG)))
    erg = await tb.suchen()
    assert erg["ergebnis"][0]["aktion"] == "Tankung vom 21.11.2026 hat schon einen Beleg"


async def test_probelauf_aendert_nichts(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass)
    await dienst(hass, "tanken", datum="2026-11-21", km=49000, liter=38.26, preis_l=1.7)
    ha_attrappe.SITZUNG.antworten.append(
        dokumente(dok(500, "e-receipt", E_BELEG), dok(700, "Beleg", BONS["jet"][0], created="2026-11-20"))
    )
    erg = await dienst(hass, "tankbelege_suchen", probelauf=True, tage=10)
    assert erg["probelauf"] is True and erg["tage"] == 10
    assert [e["aktion"] for e in erg["ergebnis"]] == ["an die Tankung vom 21.11.2026 hängen", "als Tankung vorschlagen"]
    assert len(ha_attrappe.SITZUNG.aufrufe) == 1 and tb.suche == {"seit": "", "geprueft": [], "abgelehnt": [], "nicht_doppelt": [], "dubletten": []}
    assert tb.vorschlaege() == [] and "beleg" not in datei_lesen(hass)["tankungen"][0]


async def test_suche_ohne_zugang_oder_bei_fehlern(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass, paperless=False)
    assert "Paperless-ngx" in (await dienst(hass, "tankbelege_suchen"))["fehler"]
    hass.config_entries.liste.append(PaperlessEintrag())
    ha_attrappe.SITZUNG.antworten.append((401, "Invalid token"))
    erg = await tb.suchen()
    assert erg["ok"] is False and "Token" in erg["fehler"] and tb.suche["seit"] == ""
    # Download gescheitert: nächstes Mal wieder versuchen
    ha_attrappe.SITZUNG.antworten.extend([dokumente(dok(500, "e-receipt", E_BELEG)), (500, "kaputt")])
    erg = await tb.suchen()
    assert erg["ergebnis"][0]["aktion"].startswith("Download gescheitert") and 500 not in tb.suche["geprueft"]


async def test_hochgeladener_beleg_ohne_tankung_wird_vorschlag(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass)
    paperless_antworten(inhalt=BONS["aral"][0])
    bid = (await tb.hochladen(JPEG, "image/jpeg", "", "2026-11-22"))["beleg"]["id"]
    await hass.warten()
    # Solange die Maske vermutlich noch offen ist, kein Vorschlag
    assert tb.vorschlaege() == []
    ha_attrappe.UHR.vor(minutes=11)
    v = tb.vorschlaege()
    assert [x["id"] for x in v] == [bid] and v[0]["quelle"] == "upload" and v[0]["datum"] == "2026-11-22"
    assert v[0]["werte"]["liter"] == 16.81
    assert (await dienst(hass, "tankbelege_verwerfen", id=bid))["verworfen"] == [bid]
    assert tb.vorschlaege() == [] and tb.stand(bid) is None


async def test_beleg_ersetzen_oder_tankung_loeschen_verwirft_ihn(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass, paperless=False)
    erster = (await tb.hochladen(JPEG, "image/jpeg", "", ""))["beleg"]["id"]
    zweiter = (await tb.hochladen(JPEG, "image/jpeg", "", ""))["beleg"]["id"]
    neu = await dienst(hass, "tanken", datum="2026-11-22", km=50000, liter=16.81, beleg=erster)
    await dienst(hass, "tanken", id=neu["id"], datum="2026-11-22", km=50000, liter=16.81, beleg=zweiter)
    assert tb.stand(erster) is None and tb.stand(zweiter) is not None
    await dienst(hass, "loeschen", art="tankung", id=neu["id"])
    assert tb.stand(zweiter) is None
    ha_attrappe.UHR.vor(minutes=11)
    assert tb.vorschlaege() == []


async def test_suche_laeuft_nach_dem_start_und_regelmaessig(hass: ha_attrappe.FakeHass) -> None:
    await starten(hass)
    assert any(getattr(a, "__name__", "") == "_suche_faellig" for _, a in hass.spaeter)
    assert [i for i, a in hass.intervalle if getattr(a, "__name__", "") == "_suche_faellig"] == [timedelta(minutes=20)]
    ha_attrappe.SITZUNG.antworten.append(dokumente())
    await hass.spaeter_ausloesen()
    assert ha_attrappe.SITZUNG.aufrufe[-1]["url"] == "https://dm.beispiel.de/api/documents/"


async def test_doppelt_hochgeladener_beleg_nur_einmal_vorgeschlagen(hass: ha_attrappe.FakeHass) -> None:
    tb = await starten(hass)
    paperless_antworten(inhalt=BONS["aral"][0])
    erster = (await tb.hochladen(JPEG, "image/jpeg", "", "2026-11-22"))["beleg"]["id"]
    await hass.warten()
    ha_attrappe.UHR.vor(minutes=1)
    paperless_antworten(inhalt=BONS["aral"][0], doppelt=True)
    # Paperless meldet beim zweiten Mal eine Dublette – hier Dokument 300 statt 412; gleiche Nummer erzwingen
    zweiter = (await tb.hochladen(JPEG, "image/jpeg", "", "2026-11-22"))["beleg"]["id"]
    await hass.warten()
    assert tb.belege[zweiter]["paperless_id"] != tb.belege[erster]["paperless_id"]
    ha_attrappe.UHR.vor(minutes=11)
    # gleiche Werte (Tag, Liter, Betrag) → nur der neueste wird vorgeschlagen
    assert [v["id"] for v in tb.vorschlaege()] == [zweiter]
    await dienst(hass, "tanken", datum="2026-11-22", km=50000, liter=16.81, beleg=zweiter)
    assert tb.vorschlaege() == [] and tb.stand(erster) is None


async def test_korrektur_aus_dem_assistenten(hass: ha_attrappe.FakeHass) -> None:
    """Ab 1.16.0: „War kein Tankbeleg“ – Vorschlag weg, auch nach dem nächsten Lesen; Rückgängig holt ihn wieder."""
    tb = await starten(hass)
    ha_attrappe.SITZUNG.antworten.extend([dokumente(dok(500, "e-receipt", E_BELEG)), (200, PDF, {"Content-Type": "application/pdf"})])
    await hass.spaeter_ausloesen()
    assert len(tb.belege) == 1
    stand = await dienst(hass, "verbund_korrektur", paperless_id=500)
    assert stand["posten"][0]["weg"] is False
    assert (await dienst(hass, "verbund_korrektur", paperless_id=500, aktion="weg"))["ok"] and tb.vorschlaege() == []
    assert (await dienst(hass, "verbund_korrektur", paperless_id=500))["posten"][0]["weg"]
    assert (await dienst(hass, "verbund_korrektur", paperless_id=501))["posten"] == []
    assert not (await dienst(hass, "verbund_korrektur", paperless_id=501, aktion="weg"))["ok"]
