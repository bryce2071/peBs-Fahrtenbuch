"""peBs-Verbund (ab 1.15.0): Tankungen zu Bezügen anderer Integrationen – ohne Home Assistant.

Die Zentrale im peBs Assistenten (ab 1.69.0, Beschreibung dort in ``docs/verbund.md``) fragt über den Dienst
``verbund_suchen`` nach Tankungen zu einem Paperless-Dokument (``paperless:<Kennung>``) und zu einer Abbuchung aus
peBs Kontoauszüge (``buchung:<Kennung>``, dieselbe Regel wie beim Abgleich: gleicher Betrag, höchstens 3 Tage daneben)
– so steht unter einem Tankbeleg im Assistenten bzw. unter der Tankbuchung die Tankung aus dem Fahrtenbuch. Liest nur.
"""

from __future__ import annotations

from typing import Any

from . import konto

NAME = "peBs Fahrtenbuch"
KARTE = "custom:fahrtenbuch-karte"
MAX_TREFFER = 25


def _de(t: Any) -> str:
    s = str(t or "")[:10]
    return f"{s[8:10]}.{s[5:7]}.{s[:4]}" if len(s) == 10 else ""


def _zahl(x: Any, nachkomma: int = 2) -> str:
    try:
        return f"{float(x):.{nachkomma}f}".replace(".", ",")
    except (TypeError, ValueError):
        return ""


def _tankung(t: dict[str, Any], bezug: str, zusatz: str = "") -> dict[str, Any]:
    teile = [f"{_zahl(t.get('liter'))} l", f"{_zahl(t.get('preis_l'), 3)} €/l" if t.get("preis_l") else "",
             f"km {t.get('km')}" if t.get("km") else "", "voll" if t.get("voll", True) else "teilweise", zusatz]
    return {"art": "tankung", "id": t.get("id"), "titel": f"Tankung {_de(t.get('datum'))}: {_zahl(t.get('eur'))} €",
            "text": " · ".join(x for x in teile if x), "datum": str(t.get("datum") or "")[:10] or None,
            "betrag": -float(t["eur"]) if isinstance(t.get("eur"), (int, float)) else None,
            "bezug": bezug, "stark": True, "link": {"karte": KARTE, "parameter": {}}}


def suchen(tankungen: list[dict[str, Any]], belege: dict[str, dict[str, Any]], bezuege: Any,
           buchungen: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Tankungen (und Tankbelege noch ohne Tankung) zu ``paperless:<Kennung>`` und Tankungen zu ``buchung:<Kennung>``
    (``buchungen`` = die zuletzt geholten Tankzahlungen aus peBs Kontoauszüge, nichts wird neu geholt)."""
    wunsch: dict[int, str] = {}
    zahlung: dict[str, str] = {}
    for t in bezuege if isinstance(bezuege, list) else []:
        art, _, wert = str(t or "").partition(":")
        art, wert = art.strip().lower(), wert.strip()
        if art == "paperless" and wert.isdigit():
            wunsch[int(wert)] = str(t)
        elif art == "buchung" and wert:
            zahlung[wert] = str(t)
    aus: list[dict[str, Any]] = []
    if zahlung and buchungen:
        je_id = {str(t.get("id")): t for t in tankungen or [] if isinstance(t, dict)}
        for bid, tid in konto.tankungen_zu_buchungen(buchungen, tankungen).items():
            if bid in zahlung and tid in je_id and len(aus) < MAX_TREFFER:
                aus.append(_tankung(je_id[tid], zahlung[bid], "im Fahrtenbuch eingetragen"))
    if not wunsch:
        return aus
    pl = {bid: int(b["paperless_id"]) for bid, b in (belege or {}).items()
          if isinstance(b, dict) and str(b.get("paperless_id") or "").isdigit()}
    mit_tankung: set[str] = set()
    for t in tankungen or []:
        bid = str(t.get("beleg") or "")
        pid = pl.get(bid)
        if pid not in wunsch or len(aus) >= MAX_TREFFER:
            continue
        mit_tankung.add(bid)
        aus.append(_tankung(t, wunsch[pid]))
    for bid, pid in pl.items():
        if pid in wunsch and bid not in mit_tankung and len(aus) < MAX_TREFFER:
            b = belege[bid]
            aus.append({"art": "tankbeleg", "id": bid, "titel": "Tankbeleg im Fahrtenbuch – noch keine Tankung",
                        "text": _de(b.get("datum")), "datum": str(b.get("datum") or "")[:10] or None,
                        "bezug": wunsch[pid], "stark": True, "link": {"karte": KARTE, "parameter": {}}})
    return aus
