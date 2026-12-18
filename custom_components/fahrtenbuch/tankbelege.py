"""Tankbelege lesen (ohne Home Assistant): Werte aus dem Text eines Kassenbons und Antworten von Paperless-ngx.

Der Text kommt aus der Texterkennung von Paperless-ngx. Gesucht werden Liter, Preis je Liter und Betrag der
Tankung, dazu Datum und Tankstelle:
- Am sichersten ist ein Dreiklang, der aufgeht: Liter × Preis = Betrag (auf 1,5 Cent genau). Dann stört es nicht,
  wenn die Texterkennung „l“ als „1“ liest oder noch ein Kaffee auf dem Bon steht – der Betrag ist dann der der
  Tankung, nicht die Summe des Bons. Bei mehreren passenden Dreiklängen gewinnt der mit den meisten Kennzeichen
  („l“ hinter der Menge, „€/l“ oder „x“ beim Preis, „Summe“/„EUR“ beim Betrag, Menge und Preis in derselben Zeile).
- Ab 1.13.1 zählt ein Dreiklang nur mit ausdrücklicher Literangabe: „l“/„Liter“ an der Menge oder „€/l“ am Preis
  („x“ allein reicht nicht – „0,650 kg x 1,99 EUR/kg“ auf einem Kassenbon ist keine Tankung). Eine Zahl mit anderer
  Einheit dahinter (kg, Stk, kWh …) ist keine Literangabe, und unter 1 Liter ist es keine Tankung. „x × 1,000 = x“
  beweist nichts (z. B. ein Faktor 1,000 und ein Betrag, der zweimal dasteht, in einer Lohnabrechnung) – das zählt
  nur, wenn „l“ und „€/l“ beide dabeistehen.
- Geht kein Dreiklang auf, zählen nur die Kennzeichen; ein fehlender Wert wird aus den beiden anderen berechnet.
  Das Ergebnis gilt dann als unsicher.
- Rabatt (z. B. „ClubSmart Rabatt -0,77 EUR“): Geht Betrag − Rabatt im Gesamtbetrag auf, gilt der bezahlte Betrag.
- Datum: das erste plausible Datum (höchstens 400 Tage alt, nicht in der Zukunft).
- Tankstelle: eine bekannte Marke in den ersten Zeilen.
"""

from __future__ import annotations

import datetime
import json
import re
from typing import Any

# Kennung eines Belegs: b + Zeitpunkt (JJJJMMTThhmmss) + 6 Zeichen Zufall – auch Dateiname, daher streng geprüft
ID_RE = re.compile(r"^b\d{14}-[0-9a-f]{6}$")
# Erlaubte Dateiarten → Endung
TYPEN = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/heic": "heic",
    "image/heif": "heif",
    "application/pdf": "pdf",
}

MARKEN = (
    ("Aral", r"\baral\b"),
    ("Shell", r"\bshell\b"),
    ("Esso", r"\besso\b"),
    ("JET", r"\bjet\b"),
    ("TotalEnergies", r"\btotal\s*energies\b"),
    ("Avia", r"\bavia\b"),
    ("Agip", r"\bagip\b"),
    ("Eni", r"\beni\b"),
    ("Star", r"\bstar\b"),
    ("bft", r"\bbft\b"),
    ("Westfalen", r"\bwestfalen\b"),
    ("Raiffeisen", r"\braiffeisen\b"),
    ("HEM", r"\bhem\b"),
    ("OMV", r"\bomv\b"),
    ("Orlen", r"\borlen\b"),
    ("Q1", r"\bq1\b"),
    ("Tamoil", r"\btamoil\b"),
    ("Hoyer", r"\bhoyer\b"),
    ("Globus", r"\bglobus\b"),
    ("Kaufland", r"\bkaufland\b"),
    ("Marktkauf", r"\bmarktkauf\b"),
    ("Classic", r"\bclassic\b"),
    ("Sprint", r"\bsprint\b"),
    ("BayWa", r"\bbaywa\b"),
    ("Allguth", r"\ballguth\b"),
)
_MARKEN_RE = [(name, re.compile(muster, re.IGNORECASE)) for name, muster in MARKEN]

_DATUM_RE = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})(?![\d])")
# Zahl mit 2 oder 3 Nachkommastellen (Komma oder Punkt), nicht Teil einer längeren Zahl
_ZAHL_RE = re.compile(r"(?<![\d,.])(-?)(\d{1,3})[,.](\d{2,3})(?![\d]|[,.]\d)")
_EINHEIT_L = r"(?:ltr\.?|liter|lt\.?|l|1|i|\|)"
_LITER_NACH = re.compile(r"^\s*" + _EINHEIT_L + r"(?![\w,.])", re.IGNORECASE)
_LITER_VOR = re.compile(r"(?<![/\w])(?:liter|menge|ltr|volumen)\b[^\d\n]{0,12}$", re.IGNORECASE)
# Ausdrücklich Liter davor („Liter 16,81“) – „Menge“ steht auch auf Rechnungen und Kassenbons
_LITER_VOR_AUSDRUECKLICH = re.compile(r"(?<![/\w])(?:liter|ltr)\b[^\d\n]{0,12}$", re.IGNORECASE)
# Andere Einheit hinter der Zahl: keine Literangabe („0,650 kg“, „3 Stk“, „23,45 kWh“, „8,00 h“)
_ANDERE_EINHEIT = re.compile(
    r"^\s*(?:kg|g|gr|stk\.?|st\.|stück|ml|cl|m|cm|mm|m2|m²|qm|kwh|wh|h|std\.?|min)(?!\w)", re.IGNORECASE
)
_PREIS_NACH = re.compile(r"^\s*(?:eur|euro|€)?\s*/\s*" + _EINHEIT_L + r"(?!\w)", re.IGNORECASE)
# Literpreis davor: „Preis/Liter: 1,969“, „Grundpreis EUR/l 1,969“, „je Liter 1,969“ (nicht „x“ allein)
_PREIS_JE_LITER_VOR = re.compile(
    r"(?:(?:grund)?preis\s*(?:eur|€)?\s*/\s*(?:ltr\.?|liter|l)|je\s+liter)\s*:?\s*$", re.IGNORECASE
)
# „x 1,969“, „Preis 1,969“, „Preis/Liter: 1,969“, „Grundpreis EUR/l 1,969“, „je Liter 1,969“
_PREIS_VOR = re.compile(
    r"(?:[x×*@]|(?:grund)?preis(?:\s*(?:eur|€))?(?:\s*/\s*(?:ltr\.?|liter|l))?|je\s+liter)\s*:?\s*$",
    re.IGNORECASE,
)
_BETRAG_NACH = re.compile(r"^\s*(?:eur\b|euro\b|€)", re.IGNORECASE)
_BETRAG_ZEILE = re.compile(
    r"(?:summe|gesamt|total|betrag|zu\s*zahlen|brutto|bar\b|\bec\b|girocard|karte|visa|mastercard|maestro|zahlung)",
    re.IGNORECASE,
)
_PROZENT = re.compile(r"^\s*%")
# Kraftstoff bzw. etwas anderes aus der Zapfsäule (AdBlue, Scheibenwaschwasser)
_KRAFTSTOFF = re.compile(
    r"(?:super|benzin|diesel|\be5\b|\be10\b|\b9[58]\b|plus|v-power|ultimate|excellium|fuelsave|synergy|"
    r"lpg|autogas|cng|erdgas|kraftstoff|zapfs|s[äa]ule)",
    re.IGNORECASE,
)
_RABATT = re.compile(r"(?:rabatt|nachlass|erm[äa](?:ß|ss)igung|discount|gutschein|abzug|vorteil|bonus)", re.IGNORECASE)
_KEIN_KRAFTSTOFF = re.compile(r"(?:adblue|harnstoff|scheiben|wasch|frostschutz|\b[öo]l\b|motor[öo]l)", re.IGNORECASE)

GRENZE_CENT = 0.015  # so genau muss Liter × Preis den Betrag treffen
LITER_MIN = 1.0  # darunter ist es keine Tankung (z. B. „0,65 kg“ Obst, eine Flasche Wein)


def _zahlen(text: str) -> list[dict[str, Any]]:
    """Alle Zahlen mit 2–3 Nachkommastellen samt Kennzeichen (Datumsangaben und Prozente nicht)."""
    aus: list[dict[str, Any]] = []
    zeilen = str(text or "").splitlines()
    for zi, zeile in enumerate(zeilen):
        ohne_datum = _DATUM_RE.sub(lambda m: " " * len(m.group(0)), zeile)
        # Art der Zeile (mit der davor, falls die Sorte dort steht): Kraftstoff +1, AdBlue & Co. −1
        umfeld = (zeilen[zi - 1] + " " if zi > 0 else "") + zeile
        art = -1 if _KEIN_KRAFTSTOFF.search(zeile) else (1 if _KRAFTSTOFF.search(umfeld) else 0)
        rabatt_m = bool(_RABATT.search(zeile))
        for m in _ZAHL_RE.finditer(ohne_datum):
            nach = ohne_datum[m.end() : m.end() + 16]
            if _PROZENT.match(nach):
                continue
            vor = ohne_datum[max(0, m.start() - 26) : m.start()]
            zeile_vor = ohne_datum[: m.start()]
            preis_m = bool(_PREIS_NACH.match(nach) or _PREIS_VOR.search(vor))
            andere = bool(_ANDERE_EINHEIT.match(nach))
            aus.append(
                {
                    "i": len(aus),
                    "wert": float(m.group(2) + "." + m.group(3)),
                    "dez": len(m.group(3)),
                    "neg": m.group(1) == "-" or nach.startswith("-"),
                    "zeile": zi,
                    "art": art,
                    "rabatt_m": rabatt_m,
                    "andere_einheit": andere,
                    "liter_m": not andere and bool(_LITER_NACH.match(nach) or _LITER_VOR.search(vor)),
                    # ausdrücklich Liter: „l“/„Liter“ dahinter oder „Liter“ davor (nicht „Menge“)
                    "liter_e": not andere and bool(_LITER_NACH.match(nach) or _LITER_VOR_AUSDRUECKLICH.search(vor)),
                    "preis_m": preis_m,
                    # ausdrücklich je Liter: „€/l“ dahinter oder „Preis/Liter“, „je Liter“ davor
                    "preis_je_l": bool(_PREIS_NACH.match(nach) or _PREIS_JE_LITER_VOR.search(vor)),
                    "betrag_m": not preis_m and bool(_BETRAG_NACH.match(nach) or _BETRAG_ZEILE.search(zeile_vor)),
                }
            )
    return aus


def _ist_liter(z: dict[str, Any]) -> bool:
    return not z["neg"] and not z["andere_einheit"] and LITER_MIN <= z["wert"] <= 150


def _ist_preis(z: dict[str, Any]) -> bool:
    return not z["neg"] and 0.8 <= z["wert"] <= 3.5 and (z["dez"] == 3 or z["preis_m"])


def _ist_betrag(z: dict[str, Any]) -> bool:
    return not z["neg"] and 0.4 <= z["wert"] <= 700 and z["dez"] == 2 and not z["preis_m"]


def _eins(z: dict[str, Any]) -> bool:
    return abs(z["wert"] - 1.0) < 1e-9


def _tankung_moeglich(menge: dict[str, Any], p: dict[str, Any]) -> bool:
    """Können Menge und Preis zu einer Tankung gehören? Nur mit ausdrücklicher Literangabe („l“ an der Menge oder
    „€/l“ am Preis) – und ein Faktor 1 (x × 1,000 = x) beweist nichts, außer „l“ und „€/l“ stehen beide dabei."""
    beide = menge["liter_e"] and p["preis_je_l"]
    eine = menge["liter_e"] or p["preis_je_l"]
    return bool(beide or (eine and not (_eins(p) or _eins(menge))))


def _dreiklang(zahlen: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    """Bester Dreiklang Liter × Preis = Betrag oder None."""
    liter = [z for z in zahlen if _ist_liter(z)]
    preise = [z for z in zahlen if _ist_preis(z)]
    betraege = [z for z in zahlen if _ist_betrag(z)]
    beste: tuple[tuple[float, ...], tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] | None = None
    for p in preise:
        for menge in liter:
            if menge is p or not _tankung_moeglich(menge, p):
                continue
            soll = menge["wert"] * p["wert"]
            for b in betraege:
                if b is menge or b is p:
                    continue
                abw = abs(soll - b["wert"])
                if abw > GRENZE_CENT:
                    continue
                punkte = 0
                punkte += 3 if menge["liter_m"] else 0
                punkte += 3 if p["preis_m"] else 0
                punkte += 1 if b["betrag_m"] else 0
                # Betrag steht noch einmal da (Summe, Zahlung) – nicht als Menge oder Preis
                punkte += 1 if any(z["wert"] == b["wert"] and z is not b and z is not menge for z in zahlen) else 0
                punkte += 2 if abs(menge["zeile"] - p["zeile"]) <= 1 else 0
                punkte += 3 * max(menge["art"], p["art"]) if min(menge["art"], p["art"]) >= 0 else -6
                punkte -= 3 if menge["preis_m"] or p["liter_m"] else 0
                wertung = (punkte, -abw, -menge["i"], -p["i"], -b["i"])
                if beste is None or wertung > beste[0]:
                    beste = (wertung, (menge, p, b))
    return beste[1] if beste else None


def _einzeln(zahlen: list[dict[str, Any]]) -> dict[str, Any]:
    """Werte nur über ihre Kennzeichen (ohne aufgehenden Dreiklang) – und was davon berechnet ist."""
    menge = next((z for z in zahlen if _ist_liter(z) and z["liter_m"] and not z["preis_m"] and z["art"] >= 0), None)

    def literpreis(z: dict[str, Any]) -> bool:  # ein Faktor 1,000 ohne „€/l“ ist kein Literpreis
        return _ist_preis(z) and z["art"] >= 0 and (z["preis_je_l"] or not _eins(z))

    preis = next((z for z in zahlen if literpreis(z) and z["preis_m"]), None)
    if preis is None:
        preis = next((z for z in zahlen if literpreis(z) and z["dez"] == 3 and z is not menge), None)
    betrag = next((z for z in zahlen if _ist_betrag(z) and z["betrag_m"] and z is not menge), None)
    liter = menge["wert"] if menge else None
    preis_l = preis["wert"] if preis else None
    betrag_w = betrag["wert"] if betrag else None
    berechnet: list[str] = []
    if liter is None and preis_l is None:
        # Ohne Menge und Preis ist ein Betrag nicht als Tankung zu erkennen (z. B. Einkauf im Shop)
        return {"liter": None, "preis_l": None, "betrag": None, "berechnet": berechnet}
    if liter and preis_l and betrag_w and abs(liter * preis_l - betrag_w) > GRENZE_CENT:
        # Passt nicht zusammen: Ein Preis mit 3 Stellen ist genau – dann steht im Betrag mehr als der Kraftstoff
        # (z. B. ein Kaffee). Ein Preis mit 2 Stellen ist vermutlich abgeschnitten (hochgestellte 9).
        if preis and preis["dez"] == 3:
            betrag_w = round(liter * preis_l, 2)
            berechnet.append("betrag")
        elif 0.8 <= betrag_w / liter <= 3.5 and abs(betrag_w - liter) > 0.005:
            preis_l = round(betrag_w / liter, 3)
            berechnet.append("preis_l")
    elif liter and preis_l and betrag_w is None:
        betrag_w = round(liter * preis_l, 2)
        berechnet.append("betrag")
    elif liter and betrag_w and preis_l is None and 0.8 <= betrag_w / liter <= 3.5 and abs(betrag_w - liter) > 0.005:
        preis_l = round(betrag_w / liter, 3)  # Liter = Betrag hieße 1,000 €/l – dieselbe Zahl zweimal, kein Preis
        berechnet.append("preis_l")
    elif preis_l and betrag_w and liter is None and LITER_MIN <= betrag_w / preis_l <= 150:
        liter = round(betrag_w / preis_l, 2)
        berechnet.append("liter")
    if preis_l is None:
        # Ohne (berechenbaren) Literpreis passt nichts zusammen – vermutlich gar kein Tankbeleg
        return {"liter": None, "preis_l": None, "betrag": None, "berechnet": []}
    return {"liter": liter, "preis_l": preis_l, "betrag": betrag_w, "berechnet": berechnet}


def _rabatt(zahlen: list[dict[str, Any]], menge: dict[str, Any], betrag: dict[str, Any]) -> float | None:
    """Rabatt nach der Tankung, wenn Betrag − Rabatt einen auf dem Bon genannten Betrag ergibt."""
    rabatte = [
        z for z in zahlen if z["neg"] and z["rabatt_m"] and z["dez"] == 2 and z["zeile"] >= menge["zeile"] - 2
    ]
    versuche = [[z["wert"]] for z in rabatte]
    if len(rabatte) > 1:
        versuche.insert(0, [z["wert"] for z in rabatte])
    for teile in versuche:
        rabatt = round(sum(teile), 2)
        if not 0 < rabatt < betrag["wert"]:
            continue
        bezahlt = round(betrag["wert"] - rabatt, 2)
        if any(not z["neg"] and z["betrag_m"] and abs(z["wert"] - bezahlt) <= 0.011 for z in zahlen):
            return rabatt
    return None


def _datum(text: str, heute: datetime.date) -> str | None:
    for m in _DATUM_RE.finditer(str(text or "")):
        tag, monat, jahr_text = int(m.group(1)), int(m.group(2)), m.group(3)
        jahr = int(jahr_text) + (2000 if len(jahr_text) == 2 else 0)
        try:
            d = datetime.date(jahr, monat, tag)
        except ValueError:
            continue
        if heute - datetime.timedelta(days=400) <= d <= heute + datetime.timedelta(days=1):
            return d.isoformat()
    return None


def _tankstelle(text: str) -> str | None:
    zeilen = [z for z in str(text or "").splitlines() if z.strip()][:12]
    for zeile in zeilen:
        for name, muster in _MARKEN_RE:
            if muster.search(zeile):
                return name
    return None


def werte_lesen(text: str, heute: datetime.date | None = None) -> dict[str, Any]:
    """Liter, €/l, Betrag, Datum und Tankstelle aus dem Text eines Tankbelegs.

    ``sicher`` ist True, wenn Liter × Preis = Betrag aufgeht. ``berechnet`` nennt Werte, die nicht auf dem Beleg
    gefunden, sondern aus den beiden anderen berechnet wurden.
    """
    heute = heute or datetime.date.today()
    zahlen = _zahlen(text)
    aus: dict[str, Any] = {
        "liter": None, "preis_l": None, "betrag": None, "rabatt": None, "sicher": False, "berechnet": []
    }
    drei = _dreiklang(zahlen)
    if drei is not None:
        menge, preis, betrag = drei
        aus.update(liter=menge["wert"], preis_l=preis["wert"], betrag=betrag["wert"], sicher=True)
        rabatt = _rabatt(zahlen, menge, betrag)
        if rabatt is not None:
            aus.update(betrag=round(betrag["wert"] - rabatt, 2), rabatt=rabatt)
    else:
        aus.update(_einzeln(zahlen))
    aus["datum"] = _datum(text, heute)
    aus["tankstelle"] = _tankstelle(text)
    return aus


def werte_gefunden(werte: dict[str, Any] | None) -> bool:
    return bool(werte) and any(werte.get(k) for k in ("liter", "preis_l", "betrag"))


# ---------------------------------------------------------------- Dateien


def typ_aus_inhalt(inhalt: bytes) -> str | None:
    """Dateiart an den ersten Bytes erkennen (falls der Browser keine oder eine falsche angibt)."""
    kopf = bytes(inhalt[:16])
    if kopf.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if kopf.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if kopf.startswith(b"%PDF"):
        return "application/pdf"
    if kopf[:4] == b"RIFF" and kopf[8:12] == b"WEBP":
        return "image/webp"
    if kopf[4:8] == b"ftyp" and kopf[8:12] in (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1"):
        return "image/heic"
    return None


# ---------------------------------------------------------------- Antworten von Paperless-ngx


def task_id_aus(text: str) -> str | None:
    """Kennung der Aufgabe aus der Antwort von post_document (JSON-Text "uuid" oder Objekt mit task_id)."""
    try:
        daten: Any = json.loads(text)
    except ValueError:
        daten = str(text or "").strip().strip('"')
    if isinstance(daten, dict):
        daten = daten.get("task_id") or daten.get("id") or ""
    s = str(daten or "").strip()
    return s if re.fullmatch(r"[0-9a-fA-F-]{8,64}", s) else None


def _dok_id(wert: Any) -> int | None:
    if isinstance(wert, dict):
        wert = wert.get("id")
    try:
        n = int(str(wert).strip())
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def task_auswerten(antwort: Any, task_id: str) -> dict[str, Any]:
    """Stand einer Aufgabe aus /api/tasks/?task_id=… – API 9 (Liste) und 10 (Seiten mit results).

    {"status": "laeuft"} | {"status": "fertig", "dokument": id, "doppelt": bool} | {"status": "fehler", "fehler": Text}
    """
    liste = antwort.get("results") if isinstance(antwort, dict) else antwort
    if not isinstance(liste, list):
        return {"status": "laeuft"}
    passend = [t for t in liste if isinstance(t, dict) and str(t.get("task_id") or "") == task_id]
    if not passend:
        return {"status": "laeuft"}
    t = passend[0]
    status = str(t.get("status") or "").strip().lower()
    rd = t.get("result_data") if isinstance(t.get("result_data"), dict) else {}
    ergebnis = str(t.get("result") or "")
    dok = _dok_id(t.get("related_document")) or _dok_id(rd.get("document_id"))
    if dok is None and isinstance(t.get("related_document_ids"), list) and t["related_document_ids"]:
        dok = _dok_id(t["related_document_ids"][0])
    doppelt = _dok_id(rd.get("duplicate_of"))
    if doppelt is None and isinstance(t.get("duplicate_documents"), list) and t["duplicate_documents"]:
        doppelt = _dok_id(t["duplicate_documents"][0])
    if doppelt is None and re.search(r"duplicate", ergebnis, re.IGNORECASE):
        m = re.search(r"#\s*(\d+)", ergebnis)
        doppelt = int(m.group(1)) if m else None
    if status == "success":
        if dok is None:
            m = re.search(r"document id (\d+)", ergebnis, re.IGNORECASE)
            dok = int(m.group(1)) if m else None
        if dok is None:
            return {"status": "fehler", "fehler": "Paperless hat kein Dokument gemeldet."}
        return {"status": "fertig", "dokument": dok, "doppelt": False}
    if status in ("failure", "revoked"):
        if doppelt is not None:
            return {"status": "fertig", "dokument": doppelt, "doppelt": True}
        grund = str(rd.get("error_message") or rd.get("reason") or ergebnis or "abgelehnt").strip()
        return {"status": "fehler", "fehler": grund[:200]}
    return {"status": "laeuft"}


def http_fehler(status: int, text: str) -> str:
    """Verständlicher Grund, wenn Paperless eine Anfrage ablehnt."""
    if status == 401:
        return "Paperless lehnt den Zugang ab (Token der Integration Paperless-ngx ungültig)."
    if status == 403:
        return "Der Paperless-Benutzer der Integration darf keine Dokumente hochladen."
    if status == 413:
        return "Die Datei ist Paperless zu groß."
    kurz = re.sub(r"\s+", " ", str(text or "")).strip()[:120]
    return f"Paperless antwortet mit HTTP {status}" + (f" ({kurz})" if kurz else "") + "."
