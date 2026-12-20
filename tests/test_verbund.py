"""peBs-Verbund (ab 1.15.0): Tankungen zu Bezügen anderer Integrationen – erfundene Daten."""

from __future__ import annotations

from test_assistent import tankung, zahlung

from custom_components.fahrtenbuch import konto, verbund


def test_tankung_zur_buchung_wie_beim_abgleich() -> None:
    tankungen = [tankung("2026-11-22", 64.20), tankung("2026-11-01", 40.0)]
    buchungen = [zahlung("a", "2026-11-20", 64.23), zahlung("b", "2026-11-10", 50.0)]
    assert konto.tankungen_zu_buchungen(buchungen, tankungen) == {"a": "t-2026-11-22"}
    treffer = verbund.suchen(tankungen, {}, ["buchung:a", "buchung:b"], buchungen)
    assert [t["id"] for t in treffer] == ["t-2026-11-22"]
    assert treffer[0]["bezug"] == "buchung:a" and treffer[0]["stark"] and treffer[0]["betrag"] == -64.2
    assert "eingetragen" in treffer[0]["text"]
    # ohne zuletzt geholte Buchungen nichts (es wird nichts neu geholt)
    assert verbund.suchen(tankungen, {}, ["buchung:a"], None) == []


def test_tankung_und_beleg_zum_paperless_dokument() -> None:
    t = {**tankung("2026-11-22", 64.20), "beleg": "b1"}
    belege = {"b1": {"paperless_id": 41, "datum": "2026-11-22"}, "b2": {"paperless_id": 42, "datum": "2026-11-25"},
              "b3": {"datum": "2026-11-26"}}
    treffer = verbund.suchen([t], belege, ["paperless:41", "paperless:42", "paperless:x", "anders:1"])
    assert [(x["art"], x["id"], x["bezug"]) for x in treffer] == [
        ("tankung", "t-2026-11-22", "paperless:41"), ("tankbeleg", "b2", "paperless:42")]
    assert treffer[0]["titel"] == "Tankung 22.11.2026: 64,20 €" and treffer[0]["link"]["karte"] == verbund.KARTE
    assert verbund.suchen([t], belege, []) == [] and verbund.suchen([t], belege, None) == []
