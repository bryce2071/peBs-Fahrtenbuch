"""Zündung „geparkt“ und DC-Erkennung – unabhängig von Groß-/Kleinschreibung.

MG SAIC meldet seit 2.0.0 Codes („off“, „accessory“, „charging_dc“) statt englischer Wörter
(„Off“, „Accessory“, „Charging (DC)“); beides muss erkannt werden.
"""

from __future__ import annotations

import pytest

from custom_components.fahrtenbuch import logik


@pytest.fixture(autouse=True)
def _aus_zuruecksetzen():
    alt = list(logik.AUS)
    yield
    logik.AUS[:] = alt


@pytest.mark.parametrize("pm", ["off", "Off", "OFF", " accessory ", "Accessory"])
def test_geparkt_ohne_gross_klein(pm):
    logik.AUS[:] = ["Off", "Accessory"]
    assert logik._geparkt(pm)


@pytest.mark.parametrize("pm", ["on", "On", "start", "", None])
def test_nicht_geparkt(pm):
    logik.AUS[:] = ["off", "accessory"]
    assert not logik._geparkt(pm)


def test_standard_kennt_neue_codes():
    assert logik._geparkt("off") and logik._geparkt("accessory")


@pytest.mark.parametrize(
    ("cs", "dc"),
    [
        ("charging_dc", True),
        ("Charging (DC)", True),
        ("CHARGING_DC", True),
        ("charging_ac", False),
        ("Charging (AC)", False),
        ("unrecognized_connection", False),
        ("v2x_discharging", False),
        ("", False),
        (None, False),
    ],
)
def test_dc_erkennung(cs, dc):
    assert logik._ist_dc(cs) is dc
