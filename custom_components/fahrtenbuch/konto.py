"""Tankzahlungen laut Konto (peBs Kontoauszüge) mit Tankungen und Tankbelegen abgleichen – ohne Home Assistant.

- Eine Abbuchung gilt als eingetragen, wenn eine Tankung denselben Betrag hat (auf 5 Cent) und höchstens 3 Tage
  daneben liegt. Jede Tankung deckt höchstens eine Abbuchung, die mit dem kleinsten Abstand.
- Passt eine Abbuchung zu einem Tankbeleg ohne Tankung (Vorschlag), gehört sie zu diesem Beleg und steht nicht
  noch einmal für sich da.
- Verworfene Abbuchungen („kein Tankbeleg“) merkt sich das Fahrtenbuch nur mit Kennung und Prüfsumme aus Tag,
  Betrag und Empfänger – Kontodaten selbst speichert es nicht.
- Regeln („Zahlungen an … bis … € sind kein Tankbeleg“, z. B. Waschanlage oder Shop) verwerfen passende Abbuchungen
  von selbst; einzelne lassen sich als Ausnahme wiederherstellen. Gibt es mehrere kleine offene Zahlungen an denselben
  Empfänger, schlägt das Fahrtenbuch eine Regel vor.
"""

from __future__ import annotations

import datetime
import hashlib
import math
import re
import unicodedata
from typing import Any

BETRAG_TOLERANZ = 0.05  # €
TAGE_TOLERANZ = 3
MIN_BETRAG = 10.0  # kleinere Abbuchungen (Kaffee, Luft, Waschmarke) sind nie eine Tankung
KLEIN_BIS = 30.0  # bis zu diesem Betrag schlägt das Fahrtenbuch eine Regel vor (Waschanlage, Shop …)
REGEL_MIN_ANZAHL = 2  # so viele kleine offene Zahlungen an denselben Empfänger braucht ein Vorschlag
REGEL_MAX_BIS = 100.0  # höher reicht eine Regel nie – sonst verschwänden echte Tankungen


def tag(wert: Any) -> datetime.date | None:
    try:
        return datetime.date.fromisoformat(str(wert or "")[:10])
    except ValueError:
        return None


def zahl(wert: Any) -> float | None:
    if isinstance(wert, bool):
        return None
    try:
        x = float(wert)
    except (TypeError, ValueError):
        return None
    return None if x != x else x  # NaN


def norm(text: Any) -> str:
    t = unicodedata.normalize("NFKD", str(text or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def betrag_von(b: dict[str, Any]) -> float:
    """Bezahlter Betrag einer Abbuchung (positiv)."""
    return round(-(zahl(b.get("betrag")) or 0.0), 2)


def schluessel(b: dict[str, Any]) -> str:
    """Prüfsumme aus Tag, Betrag und Empfänger – erkennt eine verworfene Abbuchung wieder, auch wenn sich ihre
    Kennung ändert (z. B. nach einem neuen Export)."""
    roh = f"{str(b.get('datum') or '')[:10]}|{abs(zahl(b.get('betrag')) or 0.0):.2f}|{norm(b.get('gegenpartei'))[:40]}"
    return hashlib.sha256(f"fahrtenbuch:{roh}".encode()).hexdigest()[:16]


def tankzahlung(b: Any) -> bool:
    """Abbuchung, die eine Tankung sein kann (Tag lesbar, mindestens 10 €, keine Umbuchung)."""
    return (isinstance(b, dict) and bool(b.get("id")) and tag(b.get("datum")) is not None and not b.get("umbuchung")
            and betrag_von(b) >= MIN_BETRAG)


def verworfen_finden(b: dict[str, Any], verworfen: list[dict[str, Any]]) -> dict[str, Any] | None:
    s = schluessel(b)
    return next((v for v in verworfen or [] if v.get("id") == b.get("id") or v.get("schluessel") == s), None)


def kompakt(text: Any) -> str:
    """Zum Vergleichen: klein, ohne Umlaute, Leer- und Sonderzeichen („Muster-Station“ = „MUSTERSTATION“)."""
    return norm(text).replace(" ", "")


def regel_passt(regel: dict[str, Any], b: dict[str, Any]) -> bool:
    """Empfänger enthält den Text der Regel (ohne Groß-/Kleinschreibung und Sonderzeichen), Betrag bis zur Grenze."""
    wer = kompakt(regel.get("wer"))
    bis = zahl(regel.get("bis")) or 0.0
    return bool(wer) and wer in kompakt(b.get("gegenpartei")) and 0 < betrag_von(b) <= bis + 1e-9


def regel_fuer(b: dict[str, Any], regeln: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    return next((r for r in regeln or [] if regel_passt(r, b)), None)


def regel_bis(betraege: list[float]) -> float:
    """Vorgeschlagene Grenze: auf volle 5 € über dem höchsten kleinen Betrag (11,25 € → 15 €)."""
    return min(KLEIN_BIS, float(math.ceil((max(betraege) + 0.01) / 5) * 5))


def regel_vorschlaege(offen: list[dict[str, Any]], regeln: list[dict[str, Any]] | None,
                      abgelehnt: list[str] | None) -> list[dict[str, Any]]:
    """Empfänger mit mehreren kleinen offenen Zahlungen (noch ohne Regel, Vorschlag nicht abgelehnt)."""
    gruppen: dict[str, list[dict[str, Any]]] = {}
    for b in offen:
        k = norm(b.get("gegenpartei"))
        if not k or k in (abgelehnt or []) or betrag_von(b) > KLEIN_BIS:
            continue
        if any(kompakt(r.get("wer")) and kompakt(r.get("wer")) in k.replace(" ", "") for r in regeln or []):
            continue
        gruppen.setdefault(k, []).append(b)
    aus = []
    for k, liste in gruppen.items():
        if len(liste) < REGEL_MIN_ANZAHL:
            continue
        betraege = [betrag_von(b) for b in liste]
        neueste = max(liste, key=lambda b: str(b.get("datum") or ""))
        aus.append({"key": k, "name": str(neueste.get("gegenpartei") or k), "anzahl": len(liste),
                    "von": min(betraege), "hoechst": max(betraege), "bis": regel_bis(betraege),
                    "datum": str(neueste.get("datum") or "")[:10]})
    return sorted(aus, key=lambda v: (-v["anzahl"], v["key"]))


def _paare(zahlungen: list[dict[str, Any]], partner: list[tuple[str, datetime.date, float]]) -> dict[str, str]:
    """Abbuchung → Partner (Tankung oder Beleg) mit gleichem Betrag und höchstens 3 Tagen Abstand, jeder Partner
    höchstens einmal; die engsten Paare zuerst."""
    kandidaten = []
    for b in zahlungen:
        t = tag(b.get("datum"))
        eur = betrag_von(b)
        for pid, ptag, peur in partner:
            abstand = abs((ptag - t).days)
            if abstand <= TAGE_TOLERANZ and abs(peur - eur) <= BETRAG_TOLERANZ + 1e-9:
                kandidaten.append((abstand, abs(peur - eur), str(b["id"]), pid))
    kandidaten.sort()
    paare: dict[str, str] = {}
    vergeben: set[str] = set()
    for _abstand, _diff, bid, pid in kandidaten:
        if bid in paare or pid in vergeben:
            continue
        paare[bid] = pid
        vergeben.add(pid)
    return paare


def zuordnen(
    buchungen: list[Any],
    tankungen: list[Any],
    belege: list[Any],
    verworfen: list[dict[str, Any]],
    regeln: list[dict[str, Any]] | None = None,
    ausnahmen: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Abbuchungen einordnen: mit Tankung → eingetragen; von Hand verworfen; zu einem Tankbeleg; per Regel verworfen
    (außer Ausnahmen); sonst offen.

    Rückgabe: ``offen`` (neueste zuerst), ``verworfen`` (neueste zuerst, von Hand und per Regel), ``per_regel``
    (Kennung → Regel), ``zu_belegen`` (Beleg-Kennung → Abbuchung), ``eingetragen`` (Anzahl mit Tankung).
    """
    zahlungen = [b for b in buchungen or [] if tankzahlung(b)]
    gesehen: set[str] = set()
    eindeutig = []
    for b in zahlungen:
        if str(b["id"]) not in gesehen:
            gesehen.add(str(b["id"]))
            eindeutig.append(b)
    zahlungen = eindeutig

    t_partner = []
    for i, t in enumerate(tankungen or []):
        if not isinstance(t, dict):
            continue
        ttag, eur = tag(t.get("datum")), zahl(t.get("eur"))
        if ttag is not None and eur is not None:
            t_partner.append((f"t{i}", ttag, eur))
    mit_tankung = _paare(zahlungen, t_partner)
    rest = [b for b in zahlungen if str(b["id"]) not in mit_tankung]

    weg, offen = [], []
    for b in rest:
        (weg if verworfen_finden(b, verworfen) else offen).append(b)

    b_partner = []
    for v in belege or []:
        if not isinstance(v, dict) or not v.get("id"):
            continue
        w = v.get("werte") or {}
        btag, eur = tag(w.get("datum") or v.get("datum")), zahl(w.get("betrag"))
        if btag is not None and eur is not None:
            b_partner.append((str(v["id"]), btag, eur))
    mit_beleg = _paare(offen, b_partner)
    zu_belegen = {pid: b for b in offen if (pid := mit_beleg.get(str(b["id"])))}
    offen = [b for b in offen if str(b["id"]) not in mit_beleg]

    per_regel: dict[str, dict[str, Any]] = {}
    bleiben = []
    for b in offen:
        r = None if verworfen_finden(b, ausnahmen or []) else regel_fuer(b, regeln)
        if r is None:
            bleiben.append(b)
        else:
            per_regel[str(b["id"])] = r
            weg.append(b)
    offen = bleiben

    def neueste(liste: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(liste, key=lambda b: (str(b.get("datum") or ""), str(b.get("id"))), reverse=True)

    return {"offen": neueste(offen), "verworfen": neueste(weg), "per_regel": per_regel, "zu_belegen": zu_belegen,
            "eingetragen": len(mit_tankung)}


def tankungen_zu_buchungen(buchungen: list[Any], tankungen: list[Any]) -> dict[str, str]:
    """Abbuchung → Kennung der Tankung, die sie deckt (dieselbe Regel wie in ``zuordnen``) – für den peBs-Verbund."""
    zahlungen, gesehen = [], set()
    for b in buchungen or []:
        if tankzahlung(b) and str(b["id"]) not in gesehen:
            gesehen.add(str(b["id"]))
            zahlungen.append(b)
    partner, kennung = [], {}
    for i, t in enumerate(tankungen or []):
        if not isinstance(t, dict) or not t.get("id"):
            continue
        ttag, eur = tag(t.get("datum")), zahl(t.get("eur"))
        if ttag is not None and eur is not None:
            partner.append((f"t{i}", ttag, eur))
            kennung[f"t{i}"] = str(t["id"])
    return {bid: kennung[p] for bid, p in _paare(zahlungen, partner).items() if p in kennung}


def letzter_km(tankungen: list[Any]) -> tuple[int, str] | None:
    """Höchster km-Stand des Verbrenners mit Tag – als Hilfe beim Eintragen."""
    beste: tuple[int, str] | None = None
    for t in tankungen or []:
        if not isinstance(t, dict):
            continue
        km = zahl(t.get("km"))
        if km is None or km <= 0:
            continue
        if beste is None or km > beste[0]:
            beste = (int(km), str(t.get("datum") or "")[:10])
    return beste
