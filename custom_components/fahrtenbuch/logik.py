"""Reine Logik des Fahrtenbuchs (ohne Home Assistant).

Die Funktionen sind 1:1 aus der früheren Pyscript-Fassung übernommen – mit denselben Namen, damit Erkennung,
Auswertung und Dateiformat gleich bleiben. Sie arbeiten wie dort auf dem Speicher ``_DB`` (Fahrten, Ladungen,
Tankungen, Orte, Preise, Einstellungen) und dem Erkennungszustand ``_Z`` dieses Moduls; die Integration lässt
deshalb nur einen Eintrag zu.

Statt fester Entitäts-IDs stehen in einem Datenstand Rollen (``odo``, ``soc`` …) – welche Entität welche Rolle
hat, legt die Einrichtung fest. Zuhause-Zonen, die Zone mit kostenlosem Laden (z. B. beim Arbeitgeber) und die
Zustände „geparkt“ setzt ``konfigurieren``.

Erkennung: Eine Fahrt ist alles zwischen zwei Ruhezuständen (Zündung aus), bei dem der km-Stand gestiegen ist.
Ladungen zuhause kommen von der Wallbox (Anstecken bis Abstecken, kWh vom Zähler, Sonnenanteil von evcc),
Ladungen unterwegs vom Ladestecker des Autos (kWh aus Akku-% × kWh je %). Tankungen des Verbrenners trägt man
von Hand ein (Verbrauch nach der Volltank-Methode).
"""

from __future__ import annotations

import datetime
import json
import math
import re

# ---------------------------------------------------------------- Rollen der Quellen
UPD = "upd"  # Zeitpunkt der letzten Fahrzeugdaten (neue Daten lösen die Verarbeitung aus)
ODO = "odo"  # km-Stand
SOC = "soc"  # Akkustand in %
PM = "pm"  # Zündung/Betriebszustand (geparkt = einer der Zustände in AUS)
CNT = "cnt"  # Verbrauchszähler seit dem letzten Laden in kWh (optional)
CS = "cs"  # Ladestatus als Text, „DC“ darin (egal wie geschrieben, z. B. „charging_dc“) = Schnelllader (optional)
GUN = "gun"  # Ladestecker steckt (on/off)
TRACKER = "tracker"  # Standort (device_tracker mit latitude, longitude, in_zones)
AA = "aa"  # optional: Android Auto des Fahrers verbunden (on/off)
WP_AUTO = "wb_auto"  # Wallbox: Auto angeschlossen (charging, ready, complete, no car)
WP_ZAEHLER = "wb_zaehler"  # Wallbox: Zähler gesamt in kWh
WP_SITZUNG = "wb_sitzung"  # Wallbox: in dieser Verbindung geladen in kWh
EVCC_SONNE = "evcc_sonne"  # evcc: Sonnenanteil der Ladung in %
EVCC_ENERGIE = "evcc_energie"  # evcc: Energie der Ladung in kWh
QUELLEN = [UPD, ODO, SOC, PM, CNT, CS, GUN, TRACKER, AA, WP_AUTO, WP_ZAEHLER, WP_SITZUNG, EVCC_SONNE, EVCC_ENERGIE]

UNGUELTIG = ["unknown", "unavailable", "None", "none", ""]
AUS = ["off", "accessory"]  # Zündung aus = geparkt (Standard, in der Einrichtung änderbar; Groß-/Kleinschreibung egal)
WP_VERBUNDEN = ["charging", "ready", "complete"]
ZUHAUSE_ZONEN = ["zone.home"]
ZONEN_NAMEN = {"zone.home": "Zuhause"}
FIRMA_ZONE = ""  # Zone mit kostenlosem Laden (z. B. beim Arbeitgeber), "" = keine
ZONENPREISE_START = {}  # €/kWh je Zone für ein neues Fahrtenbuch (die kostenlose Zone mit 0)
EINSTELLUNGEN_START = {"sonne_eur_kwh": 0.08, "adressen_osm": False}
KWH_PCT_AKKU = 0.72  # kWh je Akku-% (Verbrauchszähler des Autos), bis eigene Messwerte da sind
KWH_PCT_WB = 0.78  # kWh ab Steckdose je Akku-% (inkl. Ladeverluste), bis eigene Messwerte da sind
GESCHW = 45.0  # km/h – zum Schätzen von Beginn/Ende zwischen zwei Abfragen
WT = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]

_DB = {}
_Z = {}


def konfigurieren(heim_zonen=None, firma_zone="", firma_name="", aus=None):
    """Zonen und Zustände aus der Einrichtung übernehmen (vor dem Laden der Daten)."""
    global FIRMA_ZONE
    heim = [z for z in (heim_zonen or []) if z] or ["zone.home"]
    if "zone.home" not in heim:
        heim.insert(0, "zone.home")
    ZUHAUSE_ZONEN[:] = heim
    ZONEN_NAMEN.clear()
    for z in heim:
        ZONEN_NAMEN[z] = "Zuhause"
    FIRMA_ZONE = firma_zone or ""
    ZONENPREISE_START.clear()
    if FIRMA_ZONE:
        ZONENPREISE_START[FIRMA_ZONE] = 0.0
        if firma_name:
            ZONEN_NAMEN[FIRMA_ZONE] = firma_name
    if aus:
        AUS[:] = [str(x) for x in aus if str(x).strip()]


def _geparkt(pm):
    """Zündung aus (geparkt)? Vergleich ohne Groß-/Kleinschreibung – MG SAIC meldet seit 2.0.0 „off“ und
    „accessory“ statt „Off“ und „Accessory“."""
    return str(pm or "").strip().lower() in {str(a).strip().lower() for a in AUS}


def _ist_dc(cs):
    """Schnellladung? „DC“ als eigenes Wort im Ladestatus, egal wie geschrieben: „Charging (DC)“ (MG SAIC bis
    1.x) ebenso wie „charging_dc“ (ab 2.0.0)."""
    return "dc" in re.split(r"[^a-z0-9]+", str(cs or "").lower())


# ---------------------------------------------------------------- übernommene Funktionen der Pyscript-Fassung


def _jetzt():
    return datetime.datetime.now().astimezone()


def _iso(dt):
    if dt is None:
        return None
    return dt.astimezone().isoformat(timespec="seconds")


def _dt(x):
    if x is None:
        return None
    if isinstance(x, datetime.datetime):
        d = x
    else:
        s = str(x).strip()
        if s in UNGUELTIG:
            return None
        try:
            d = datetime.datetime.fromisoformat(s)
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return d.astimezone()


def _zahl(v, standard):
    if v is None:
        return standard
    try:
        x = float(v)
    except (TypeError, ValueError):
        return standard
    if x != x:
        return standard
    return x


def _r(x, n=1):
    if x is None:
        return None
    return round(float(x), n)


def _abstand_m(lat1, lon1, lat2, lon2):
    try:
        p1 = math.radians(float(lat1))
        p2 = math.radians(float(lat2))
        dp = p2 - p1
        dl = math.radians(float(lon2) - float(lon1))
    except (TypeError, ValueError):
        return None
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371000.0 * math.asin(math.sqrt(min(1.0, h)))


def _minus_h(t_iso, stunden):
    return _iso(_dt(t_iso) - datetime.timedelta(hours=stunden))


def _plus_h(t_iso, stunden):
    return _iso(_dt(t_iso) + datetime.timedelta(hours=stunden))


def _spaeter(a, b):
    """Späterer von zwei ISO-Zeitpunkten."""
    if a is None:
        return b
    if b is None:
        return a
    return a if _dt(a) >= _dt(b) else b


def _frueher(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return a if _dt(a) <= _dt(b) else b


def _g(v, eid):
    x = v.get(eid)
    if x is None:
        return None
    z = x[0]
    if z is None or str(z) in UNGUELTIG:
        return None
    return z


def _baue_datenstand(v):
    """v = {entity_id: [zustand, attribute]} → Datenstand des E-Autos (dict) oder None."""
    odo = _zahl(_g(v, ODO), None)
    soc = _zahl(_g(v, SOC), None)
    if odo is None or soc is None or odo <= 0 or soc < 0 or soc > 100:
        return None
    t = _dt(_g(v, UPD))
    if t is None:
        return None
    a = (v.get(TRACKER) or [None, {}])[1] or {}
    zonen = a.get("in_zones")
    if zonen is None:
        zonen = a.get("zonen") or []
    lat = a.get("latitude")
    if lat is None:
        lat = a.get("lat")
    lon = a.get("longitude")
    if lon is None:
        lon = a.get("lon")
    return {"t": _iso(t), "odo": int(round(odo)), "soc": round(soc, 1), "pm": str(_g(v, PM) or ""),
            "cnt": _zahl(_g(v, CNT), None), "cs": str(_g(v, CS) or ""), "gun": _g(v, GUN) == "on",
            "aa": _g(v, AA) == "on", "wb": _g(v, WP_AUTO) in WP_VERBUNDEN,
            "lat": _zahl(lat, None), "lon": _zahl(lon, None), "zonen": [str(x) for x in zonen]}


def _wb_messung(v, ctx):
    evcc_kwh = _zahl(_g(v, EVCC_ENERGIE), None)
    sonne = None
    if evcc_kwh is not None and evcc_kwh > 0.1:
        sonne = _zahl(_g(v, EVCC_SONNE), None)
    heim = ctx.get("heim") or [None, None]
    return {"zaehler": _zahl(_g(v, WP_ZAEHLER), None), "sitzung": _zahl(_g(v, WP_SITZUNG), None),
            "soc": _zahl(_g(v, SOC), None), "odo": _zahl(_g(v, ODO), None), "sonne": sonne,
            "evcc_kwh": evcc_kwh, "netzpreis": ctx.get("strompreis"),
            "ort": {"lat": heim[0], "lon": heim[1], "zonen": ["zone.home"]}}


def _zuhause(s):
    return len([z for z in (s.get("zonen") or []) if z in ZUHAUSE_ZONEN]) > 0


def _ort_von(s):
    return {"lat": s.get("lat"), "lon": s.get("lon"), "zonen": list(s.get("zonen") or [])}


def _ruhe(s):
    r = dict(s)
    r.pop("an_seit", None)
    return r


def _fahrt_beginn(r, s):
    """Fahrt öffnen: Start = letzter Ruhezustand r, erste Abfrage mit gestiegenem km-Stand s."""
    weg = s["odo"] - r["odo"]
    if r.get("an_seit"):
        t0 = r["an_seit"]
        ca = False
        ank = _frueher(s["t"], _plus_h(t0, weg / GESCHW))
    else:
        t0 = _spaeter(r["t"], _minus_h(s["t"], weg / GESCHW))
        ca = weg > 3
        ank = s["t"]
    return {"start": r, "t0": t0, "ca": ca, "aa": bool(s.get("aa")), "prev_t": s["t"], "prev_odo": s["odo"],
            "ank": ank, "odo_max": s["odo"], "odo_t": s["t"], "n": 1}


def _fahrt_fortschritt(f, s):
    """Weitere Abfrage während einer Fahrt: geschätzte Ankunft nachführen. Grundlage ist die letzte Abfrage
    mit gestiegenem km-Stand – liefert das Auto nachts veraltete Daten und erst morgens den neuen km-Stand,
    wird die Restfahrt direkt an die letzte gesehene Bewegung angehängt."""
    if s["odo"] > f["odo_max"]:
        dt_h = (s["odo"] - f["odo_max"]) / GESCHW
        f["ank"] = _frueher(s["t"], _plus_h(f.get("odo_t") or f["prev_t"], dt_h))
        f["odo_max"] = s["odo"]
        f["odo_t"] = s["t"]
    if s.get("aa"):
        f["aa"] = True
    f["prev_t"] = s["t"]
    f["prev_odo"] = s["odo"]
    f["n"] = int(f.get("n", 1)) + 1


def _fahrt_ende(f, s):
    st = f["start"]
    t1 = f.get("ank") or s["t"]
    ca = bool(f.get("ca", False)) or int(f.get("n", 1)) <= 1
    t0 = f["t0"]
    if _dt(t0) > _dt(t1):
        t0 = t1
    c0 = st.get("cnt")
    c1 = s.get("cnt")
    return {"t0": t0, "t1": t1, "ca": ca, "odo0": int(st["odo"]), "odo1": int(s["odo"]),
            "soc0": st["soc"], "soc1": s["soc"], "cnt0": c0, "cnt1": c1,
            "von": _ort_von(st), "nach": _ort_von(s), "aa": bool(f.get("aa")),
            "laden_dazwischen": s["soc"] > st["soc"] + 1}


def _laden_u_ende(lu):
    plus = lu["soc_max"] - lu["soc_vor"]
    if plus < 1.0:
        return None
    return {"art": "unterwegs", "t0": lu["t0"], "t1": lu["t1"], "odo": int(lu["odo"]),
            "soc_vor": lu["soc_vor"], "soc_nach": lu["soc_max"], "dc": bool(lu.get("dc")), "ort": lu["ort"]}


def _schritt(z, s):
    """Einen Datenstand des E-Autos verarbeiten. z = Zustand (wird geändert). Rückgabe: neue Rohdaten
    als Liste von [art, daten] mit art „fahrt“ oder „laden“."""
    neu = []
    r = z.get("ruhe")
    if r is None:
        z["ruhe"] = _ruhe(s)
        return neu
    if s["odo"] < r["odo"] - 1:
        return neu  # Datenfehler (km-Stand rückwärts)
    faehrt = not _geparkt(s["pm"])
    bewegt = s["odo"] >= r["odo"] + 1
    zuhause = _zuhause(s)
    # 1) Laden unterwegs – am Ladestecker des Autos (zuhause zählt die Wallbox)
    lu = z.get("laden_u")
    if lu is not None:
        if s["gun"] and not bewegt:
            lu["soc_max"] = max(lu["soc_max"], s["soc"])
            lu["t1"] = s["t"]
            if _ist_dc(s["cs"]):
                lu["dc"] = True
        else:
            roh = _laden_u_ende(lu)
            if roh is not None:
                neu.append(["laden", roh])
            z["laden_u"] = None
            lu = None
    if lu is None and s["gun"] and not bewegt and not zuhause and not s.get("wb") and z.get("laden_h") is None:
        z["laden_u"] = {"t0": s["t"], "t1": s["t"], "soc_vor": min(r["soc"], s["soc"]), "soc_max": s["soc"],
                        "odo": s["odo"], "ort": _ort_von(s), "dc": _ist_dc(s["cs"])}
    # 2) Laden zuhause (Wallbox-Sitzung offen): Akku mitschreiben
    lh = z.get("laden_h")
    if lh is not None:
        lh["soc_vor"] = s["soc"] if lh.get("soc_vor") is None else min(lh["soc_vor"], s["soc"])
        lh["soc_max"] = s["soc"] if lh.get("soc_max") is None else max(lh["soc_max"], s["soc"])
        lh["odo"] = max(int(lh.get("odo") or 0), int(s["odo"]))
    # 3) Fahrten
    f = z.get("fahrt")
    if f is None and bewegt:
        f = _fahrt_beginn(r, s)
        z["fahrt"] = f
    elif f is not None:
        _fahrt_fortschritt(f, s)
    if f is not None:
        if not faehrt:
            if s["odo"] >= f["start"]["odo"] + 1:
                neu.append(["fahrt", _fahrt_ende(f, s)])
            z["fahrt"] = None
            z["ruhe"] = _ruhe(s)
        return neu
    if faehrt:
        if not r.get("an_seit"):
            r["an_seit"] = s["t"]
        return neu
    # geparkt, nicht bewegt: Akku gestiegen, ohne dass ein Ladestecker gesehen wurde?
    if (not zuhause and not s["gun"] and z.get("laden_u") is None and z.get("laden_h") is None
            and s["soc"] >= r["soc"] + 3):
        neu.append(["laden", {"art": "unterwegs", "erkannt": True, "t0": r["t"], "t1": s["t"], "odo": int(s["odo"]),
                              "soc_vor": r["soc"], "soc_nach": s["soc"], "dc": False, "ort": _ort_von(s)}])
    z["ruhe"] = _ruhe(s)
    return neu


def _wallbox(z, wert, t, m):
    """Zustandswechsel der Wallbox (Auto angeschlossen?) verarbeiten. Rückgabe wie _schritt."""
    neu = []
    lh = z.get("laden_h")
    if wert in WP_VERBUNDEN:
        if lh is None:
            lh = {"t0": t, "z0": m.get("zaehler"), "s_max": m.get("sitzung") or 0.0, "soc_vor": m.get("soc"),
                  "soc_max": m.get("soc"), "odo": m.get("odo"), "lad_t0": None, "lad_t1": None, "ort": m.get("ort")}
            z["laden_h"] = lh
            lu = z.get("laden_u")
            if lu is not None:
                z["laden_u"] = None  # die Wallbox misst genauer
        if lh.get("z0") is None and m.get("zaehler") is not None:
            lh["z0"] = m["zaehler"]
        if m.get("sitzung") is not None:
            lh["s_max"] = max(lh.get("s_max") or 0.0, m["sitzung"])
        if wert == "charging":
            if lh.get("lad_t0") is None:
                lh["lad_t0"] = t
            lh["lad_t1"] = None
        elif lh.get("lad_t0") is not None and lh.get("lad_t1") is None:
            lh["lad_t1"] = t
    elif wert == "no car" and lh is not None:
        kwh = None
        z1 = m.get("zaehler")
        if lh.get("z0") is not None and z1 is not None and z1 >= lh["z0"]:
            kwh = z1 - lh["z0"]
        smax = max(lh.get("s_max") or 0.0, m.get("sitzung") or 0.0)
        if (kwh is None or kwh < 0.05) and smax > 0.3:
            kwh = smax
        nach = [x for x in [lh.get("soc_max"), m.get("soc")] if x is not None]
        soc_nach = max(nach) if nach else None
        if kwh is not None and kwh >= 0.3:
            neu.append(["laden", {"art": "zuhause", "t0": lh.get("lad_t0") or lh["t0"], "t1": lh.get("lad_t1") or t,
                                  "angesteckt": lh["t0"], "abgesteckt": t, "kwh": round(kwh, 2),
                                  "soc_vor": lh.get("soc_vor"), "soc_nach": soc_nach,
                                  "odo": int(lh.get("odo") or m.get("odo") or 0), "sonne_pct": m.get("sonne"),
                                  "netzpreis": m.get("netzpreis"), "ort": lh.get("ort") or m.get("ort")}])
        z["laden_h"] = None
    return neu


def _zone_name(eid, zl):
    if eid in ZONEN_NAMEN:
        return ZONEN_NAMEN[eid]
    for z in zl or []:
        if z["id"] == eid:
            return z["name"]
    return eid.replace("zone.", "").replace("_", " ")


def _geo_key(lat, lon):
    return "%.3f,%.3f" % (float(lat), float(lon))


def _km_text(km):
    if km < 10:
        return ("%.1f km" % km).replace(".", ",")
    return str(int(round(km))) + " km"


def _ort_text(o, eigen, zl, heim):
    """Anzeigename eines Ortes: eigener Name, Zone (damals oder heute), benannter Ort, Adresse,
    sonst Entfernung von zuhause. Rückgabe [name, schlüssel]."""
    if eigen:
        return [eigen, "eigen"]
    o = o or {}
    zs = o.get("zonen") or []
    for x in zs:
        if x in ZUHAUSE_ZONEN:
            return ["Zuhause", "zone.home"]
    if zs:
        return [_zone_name(zs[0], zl), zs[0]]
    lat = o.get("lat")
    lon = o.get("lon")
    if lat is None or lon is None:
        return ["unbekannt", ""]
    for zz in zl:
        d = _abstand_m(lat, lon, zz["lat"], zz["lon"])
        if d is not None and d <= zz["radius"]:
            return ["Zuhause" if zz["id"] in ZUHAUSE_ZONEN else zz["name"], zz["id"]]
    for p in _DB.get("orte") or []:
        d = _abstand_m(lat, lon, p.get("lat"), p.get("lon"))
        if d is not None and d <= _zahl(p.get("radius"), 150.0):
            return [p["name"], "ort:" + p["id"]]
    g = (_DB.get("geo") or {}).get(_geo_key(lat, lon))
    if g:
        return [g, "adresse"]
    heim = heim or [None, None]
    d = _abstand_m(lat, lon, heim[0], heim[1])
    if d is not None:
        return ["unterwegs, " + _km_text(d / 1000.0) + " von zuhause", ""]
    return ["unterwegs", ""]


def _ortpreis(key):
    if not key:
        return None
    if key.startswith("zone."):
        p = (_DB.get("zonenpreise") or {}).get(key)
        return None if p is None else float(p)
    if key.startswith("ort:"):
        for p in _DB.get("orte") or []:
            if "ort:" + p["id"] == key and p.get("preis_kwh") is not None:
                return float(p["preis_kwh"])
    return None


def _neue_id(prefix, t_iso, liste):
    d = _dt(t_iso) or _jetzt()
    basis = prefix + "-" + d.strftime("%Y%m%d-%H%M")
    ids = [x.get("id") for x in liste]
    if basis not in ids:
        return basis
    n = 2
    while basis + "-" + str(n) in ids:
        n = n + 1
    return basis + "-" + str(n)


def _ist_doppelt(art, e):
    if art == "fahrt":
        for x in _DB["fahrten"]:
            if abs(int(x.get("odo0", -99)) - int(e["odo0"])) <= 1 and abs(int(x.get("odo1", -99)) - int(e["odo1"])) <= 1:
                return True
        return False
    for x in _DB["ladungen"]:
        a0 = _dt(x.get("t0"))
        a1 = _dt(x.get("t1")) or a0
        b0 = _dt(e.get("t0"))
        b1 = _dt(e.get("t1")) or b0
        if a0 is None or b0 is None:
            continue
        if a0 <= b1 + datetime.timedelta(minutes=30) and b0 <= a1 + datetime.timedelta(minutes=30):
            if x.get("art") == e.get("art") or abs(_zahl(x.get("soc_nach"), 0) - _zahl(e.get("soc_nach"), 0)) < 3:
                return True
    return False


def _finden(art, eid):
    liste = _DB.get({"fahrt": "fahrten", "ladung": "ladungen", "tankung": "tankungen"}.get(art, art)) or []
    for x in liste:
        if x.get("id") == eid:
            return x
    return None


def _kalibrierung(fahrten=None, ladungen=None):
    if fahrten is None:
        fahrten = _DB["fahrten"]
    if ladungen is None:
        ladungen = _DB["ladungen"]
    s_kwh = 0.0
    s_pct = 0.0
    n = 0
    for f in fahrten:
        c0 = f.get("cnt0")
        c1 = f.get("cnt1")
        used = _zahl(f.get("soc0"), 0) - _zahl(f.get("soc1"), 0)
        if c0 is None or c1 is None or c1 <= c0 or used < 3:
            continue
        q = (c1 - c0) / used
        if 0.4 <= q <= 1.3:
            s_kwh = s_kwh + (c1 - c0)
            s_pct = s_pct + used
            n = n + 1
    akku = (s_kwh / s_pct) if (n >= 3 and s_pct > 0) else KWH_PCT_AKKU
    w_kwh = 0.0
    w_pct = 0.0
    m = 0
    for l in ladungen:
        if l.get("art") != "zuhause" or l.get("kwh") is None or l.get("soc_vor") is None or l.get("soc_nach") is None or l.get("nach_geschaetzt"):
            continue
        plus = float(l["soc_nach"]) - float(l["soc_vor"])
        if plus < 10:
            continue
        q = float(l["kwh"]) / plus
        if 0.5 <= q <= 1.3:
            w_kwh = w_kwh + float(l["kwh"])
            w_pct = w_pct + plus
            m = m + 1
    wb = (w_kwh / w_pct) if (m >= 1 and w_pct > 0) else KWH_PCT_WB
    return {"akku": round(akku, 3), "wb": round(wb, 3), "akku_n": n, "wb_n": m}


def _monat(t_iso):
    d = _dt(t_iso)
    return d.strftime("%Y-%m") if d is not None else ""


def _ladungen_auswerten(kal, ctx, ladungen):
    zl = ctx["zl"]
    sonne_preis = _zahl((_DB.get("einstellungen") or {}).get("sonne_eur_kwh"), 0.08)
    aus = []
    sortiert = sorted([[_ts(l.get("t0")), l] for l in ladungen], key=lambda e: e[0])
    for e in sortiert:
        x = dict(e[1])
        vor = _zahl(x.get("soc_vor"), None)
        nach = _zahl(x.get("soc_nach"), None)
        plus = (nach - vor) if (vor is not None and nach is not None) else None
        x["plus"] = _r(plus, 1)
        if x.get("kwh_eingetragen") is not None:
            kwh = float(x["kwh_eingetragen"])
            kq = "eingetragen"
        elif x.get("kwh") is not None:
            kwh = float(x["kwh"])
            kq = "Wallbox"
        elif plus is not None and plus > 0:
            kwh = plus * kal["wb"]
            kq = "geschätzt"
        else:
            kwh = None
            kq = ""
        x["kwh_wert"] = _r(kwh, 2)
        x["kwh_quelle"] = kq
        name_key = _ort_text(x.get("ort"), x.get("ort_name"), zl, ctx["heim"])
        x["ort_text"] = name_key[0]
        x["ort_key"] = name_key[1]
        preis = None
        pq = ""
        eur = None
        netz_kwh = None
        sonne_kwh = None
        if x.get("betrag") is not None:
            eur = float(x["betrag"])
            preis = (eur / kwh) if kwh else None
            pq = "eingetragen"
        elif x.get("preis_kwh") is not None:
            preis = float(x["preis_kwh"])
            pq = "eingetragen"
        elif x.get("art") == "zuhause":
            netz = _zahl(x.get("netzpreis"), ctx["strompreis"])
            sp = x.get("sonne_pct")
            if sp is None:
                preis = netz
                pq = "Netzstrom (Sonnenanteil unbekannt)"
            else:
                s = max(0.0, min(100.0, float(sp))) / 100.0
                preis = (1 - s) * netz + s * sonne_preis
                pq = "Netz/Sonne"
                if kwh is not None:
                    sonne_kwh = kwh * s
                    netz_kwh = kwh - sonne_kwh
            if kwh is not None and netz_kwh is None:
                netz_kwh = kwh
                sonne_kwh = 0.0
        else:
            p = _ortpreis(x["ort_key"])
            if p is not None:
                preis = p
                pq = "kostenlos" if p == 0 else "Preis des Ortes"
        if eur is None and preis is not None and kwh is not None:
            eur = kwh * preis
        x["preis"] = _r(preis, 3)
        x["preis_quelle"] = pq
        x["eur"] = _r(eur, 2)
        x["netz_kwh"] = _r(netz_kwh, 2)
        x["sonne_kwh"] = _r(sonne_kwh, 2)
        x["firma"] = bool(FIRMA_ZONE) and x["ort_key"] == FIRMA_ZONE
        aus.append(x)
    for i in range(len(aus)):
        x = aus[i]
        x["km_seit"] = None
        x["akku_seit"] = None
        x["verbrauch_seit"] = None
        x["verbrauch_einfach"] = None
        x["kwh_seit"] = None
        if i == 0:
            continue
        p = aus[i - 1]
        km = int(x.get("odo") or 0) - int(p.get("odo") or 0)
        if km <= 0:
            continue
        x["km_seit"] = km
        if p.get("soc_nach") is not None and x.get("soc_vor") is not None:
            used = float(p["soc_nach"]) - float(x["soc_vor"])
            x["akku_seit"] = _r(used, 1)
            plus = x.get("plus")
            je = kal["wb"]
            if plus is not None and plus >= 5 and x.get("kwh_wert") and not x.get("nach_geschaetzt"):
                q = float(x["kwh_wert"]) / float(plus)
                if 0.5 <= q <= 1.1:
                    je = q
            if used > 0 and km >= 3:
                x["kwh_seit"] = _r(used * je, 2)
                x["verbrauch_seit"] = _r(used * je / km * 100.0, 1)
        if p.get("kwh_wert") and km >= 3:
            x["verbrauch_einfach"] = _r(float(p["kwh_wert"]) / km * 100.0, 1)
    return aus


def _fahrten_auswerten(kal, ctx, fahrten, ladungen):
    zl = ctx["zl"]
    aus = []
    sortiert = sorted([[_ts(f.get("t0")), f] for f in fahrten], key=lambda e: e[0])
    for e in sortiert:
        x = dict(e[1])
        km = int(x.get("odo1") or 0) - int(x.get("odo0") or 0)
        used = _zahl(x.get("soc0"), 0) - _zahl(x.get("soc1"), 0)
        x["km"] = km
        x["akku_verbraucht"] = _r(used, 1)
        kwh = None
        kq = ""
        auto = x.get("kwh_zaehler")
        if auto is not None:
            kwh = auto
            kq = "Verbrauchszähler des Autos"
        if kwh is None and used > 0.2 and not x.get("laden_dazwischen"):
            kwh = used * kal["akku"]
            kq = "aus Akku-%"
        x["kwh"] = _r(kwh, 2)
        x["kwh_quelle"] = kq
        x["kwh_100"] = _r(kwh / km * 100.0, 1) if (kwh is not None and km >= 1) else None
        vn = _ort_text(x.get("von"), x.get("von_name"), zl, ctx["heim"])
        nn = _ort_text(x.get("nach"), x.get("nach_name"), zl, ctx["heim"])
        x["von_text"] = vn[0]
        x["von_key"] = vn[1]
        x["nach_text"] = nn[0]
        x["nach_key"] = nn[1]
        x["eur"] = None
        aus.append(x)
    # Kosten: gleitender Durchschnittspreis des Akkuinhalts (€ je Akku-%)
    ereignisse = []
    for l in ladungen:
        ereignisse.append([_ts(l.get("t1") or l.get("t0")), 0, "l", l])
    for f in aus:
        ereignisse.append([_ts(f.get("t1") or f.get("t0")), 1, "f", f])
    ereignisse = sorted(ereignisse, key=lambda e: [e[0], e[1]])
    p = None
    p_start = ctx["strompreis"] * kal["wb"]
    for e in ereignisse:
        x = e[3]
        if p is None:
            p = p_start
        if e[2] == "l":
            plus = x.get("plus")
            if plus is None or plus <= 0:
                continue
            q = (float(x["eur"]) / float(plus)) if x.get("eur") is not None else p
            inhalt = max(_zahl(x.get("soc_vor"), 0), 0.0)
            p = (inhalt * p + plus * q) / (inhalt + plus) if (inhalt + plus) > 0 else q
        else:
            used = x.get("akku_verbraucht")
            if used is not None and used > 0 and not x.get("laden_dazwischen"):
                x["eur"] = _r(used * p, 2)
                x["eur_je_pct"] = _r(p, 4)
    return aus


LUECKE_ANTEIL = 0.7  # ab 1.19.0: unter 70 % des üblichen Verbrauchs fehlt vermutlich eine Tankung …
LUECKE_MIN_L = 10.0  # … wenn dabei mindestens so viele Liter fehlen


def _median(werte):
    w = sorted(werte)
    n = len(w)
    return None if n == 0 else (w[n // 2] if n % 2 else (w[n // 2 - 1] + w[n // 2]) / 2.0)


def _luecken(aus, annahme=None):
    """Fehlt ein Tankbeleg? Zwischen zwei Volltankungen passen die Liter nicht zu den Kilometern: Verbrauch weit unter
    dem üblichen (Median der anderen Zeiträume, sonst angenommener Verbrauch). Ein auffälliger Zeitraum bekommt „luecke“
    und zählt nirgends mit, bis entschieden ist. Entscheidung an der Tankung am Ende des Zeitraums („luecke_wahl“: art
    „aus“ = nicht mitrechnen, „stimmt“ = zählt); sie gilt nur, solange km und Liter des Zeitraums gleich bleiben."""
    zeiten = [x for x in aus if x.get("intervall_km")]
    raus = []
    for x in zeiten:
        wahl = x.get("luecke_wahl") or {}
        gilt = wahl.get("km") == x["intervall_km"] and abs(_zahl(wahl.get("liter"), -1) - x["intervall_l"]) < 0.011
        art = str(wahl.get("art") or "") if gilt else ""
        if art == "stimmt":
            x["luecke_stimmt"] = True
            continue
        andere = [y["l100"] for y in zeiten if y is not x
                  and (y.get("luecke_wahl") or {}).get("art") != "aus"]
        soll = _median(andere) if andere else _zahl(annahme, 0)
        fehlt = (soll or 0) / 100.0 * x["intervall_km"] - x["intervall_l"]
        if art != "aus" and not (soll and x["l100"] < LUECKE_ANTEIL * soll and fehlt >= LUECKE_MIN_L):
            continue
        raus.append((x, {"status": "aus" if art == "aus" else "offen", "km": x["intervall_km"],
                         "liter": x["intervall_l"], "l100": x["l100"], "eur100": x["eur100"],
                         "soll": _r(soll, 1) if soll else None, "fehlt": _r(max(fehlt, 0.0), 0),
                         "von": x["intervall_von"], "bis": x.get("datum")}))
    for x, luecke in raus:  # erst zum Schluss, damit alle Zeiträume gegen dieselben Werte geprüft werden
        x["luecke"] = luecke
        for k in ("l100", "eur100", "intervall_km", "intervall_l", "intervall_eur"):
            x[k] = None


def _tankungen_auswerten(annahme=None):
    aus = []
    prev = None
    prev_voll = None
    offen_l = 0.0
    offen_eur = 0.0
    for t in sorted(_DB["tankungen"], key=lambda x: [int(x.get("km") or 0), x.get("datum") or ""]):
        x = dict(t)
        liter = _zahl(x.get("liter"), 0)
        eur = _zahl(x.get("eur"), 0)
        # nachgetragene Tankung ohne Beleg: km-Stand nur geschätzt, also keine Strecke daraus ableiten
        x["km_seit"] = (int(x["km"]) - int(prev["km"])) if prev is not None and not x.get("km_geschaetzt") else None
        x["l100"] = None
        x["eur100"] = None
        x["intervall_km"] = None
        x["intervall_von"] = None
        x["intervall_l"] = None
        x["intervall_eur"] = None
        offen_l = offen_l + liter
        offen_eur = offen_eur + eur
        if x.get("voll", True):
            if prev_voll is not None:
                d = int(x["km"]) - int(prev_voll["km"])
                if d > 0:
                    x["intervall_km"] = d
                    x["intervall_von"] = prev_voll.get("datum")
                    x["intervall_l"] = _r(offen_l, 2)
                    x["intervall_eur"] = _r(offen_eur, 2)
                    x["l100"] = _r(offen_l / d * 100.0, 2)
                    x["eur100"] = _r(offen_eur / d * 100.0, 2)
            prev_voll = x
            offen_l = 0.0
            offen_eur = 0.0
        if not x.get("km_geschaetzt"):
            prev = x
        aus.append(x)
    _luecken(aus, annahme)
    return aus


def _zaehler_kwh(f, nach_ladung):
    """Energie der Fahrt aus dem Verbrauchszähler des Autos, wenn plausibel (5–80 kWh/100 km). Der Zähler beginnt
    bei jedem Laden bei 0 – lag eine Ladung direkt vor der Fahrt, zählt der Stand am Ende der Fahrt."""
    c0 = f.get("cnt0")
    c1 = f.get("cnt1")
    km = int(f.get("odo1") or 0) - int(f.get("odo0") or 0)
    if c1 is None or km < 1:
        return None
    if c0 is not None and c1 >= c0:
        e = c1 - c0
    elif nach_ladung:
        e = c1
    else:
        return None
    if e <= 0:
        return None
    grenze = 1.0 if km < 3 else 0.8
    if not (0.05 <= e / km <= grenze):
        return None
    return e


def _korrigieren(fahrten, ladungen, kal):
    """Akku- und km-Stände rund um Ladungen nachbessern – manche Fahrzeug-Clouds melden sich nur alle 5–60 min:
    - km-Stand einer Ladung mindestens der km-Stand am Ende der Fahrt davor, Akku vorher höchstens deren Ende
    - fährt das Auto direkt nach einer Ladung los, wird der Akku beim Abstecken aus dem Fahrtende und dem
      Verbrauchszähler zurückgerechnet (gilt für den Start der Fahrt und das Ende der Ladung)."""
    gut_e = 0.0
    gut_km = 0
    for f in fahrten:
        e = _zaehler_kwh(f, False)
        if e is not None:
            gut_e = gut_e + e
            gut_km = gut_km + int(f["odo1"]) - int(f["odo0"])
    kwh_km = (gut_e / gut_km) if gut_km >= 50 else 0.25
    alles = []
    for f in fahrten:
        alles.append([_ts(f.get("t0")), 1, f])
    for l in ladungen:
        alles.append([_ts(l.get("t0")), 0, l])
    alles = sorted(alles, key=lambda e: [e[0], e[1]])
    vorige_fahrt = None
    ladung = None
    for e in alles:
        x = e[2]
        if e[1] == 0:
            if vorige_fahrt is not None:
                if int(vorige_fahrt.get("odo1") or 0) > int(x.get("odo") or 0):
                    x["odo"] = int(vorige_fahrt["odo1"])
                if (x.get("soc_vor") is not None and vorige_fahrt.get("soc1") is not None
                        and vorige_fahrt["soc1"] < x["soc_vor"]):
                    x["soc_vor"] = vorige_fahrt["soc1"]
            ladung = x
            continue
        x["kwh_zaehler"] = _zaehler_kwh(x, ladung is not None)
        if ladung is not None and (_ts(x.get("t0")) - _ts(ladung.get("t1") or ladung.get("t0"))) <= 12 * 3600:
            km = int(x.get("odo1") or 0) - int(x.get("odo0") or 0)
            energie = x["kwh_zaehler"]
            if energie is None and x.get("soc1") is not None and x.get("soc0") is not None:
                akku_e = (x["soc0"] - x["soc1"]) * kal["akku"]
                if x["soc1"] > x["soc0"] + 1 or (km >= 10 and akku_e / km < 0.08):
                    energie = km * kwh_km
            if energie is not None and x.get("soc1") is not None:
                schaetz = min(100.0, round(x["soc1"] + energie / kal["akku"], 1))
                if ladung.get("kwh") is not None and ladung.get("soc_vor") is not None:
                    schaetz = min(schaetz, round(ladung["soc_vor"] + float(ladung["kwh"]) / 0.55, 1))
                if x.get("soc0") is None or schaetz > x["soc0"] + 2:
                    x["soc0"] = schaetz
                    x["soc0_geschaetzt"] = True
                    if ladung.get("soc_nach") is None or schaetz > ladung["soc_nach"] + 0.5:
                        ladung["soc_nach"] = schaetz
                        ladung["nach_geschaetzt"] = True
        if x.get("soc0") is not None and x.get("soc1") is not None:
            x["laden_dazwischen"] = x["soc1"] > x["soc0"] + 1
        vorige_fahrt = x
        ladung = None


def _auswerten_n(ctx):
    kal = _kalibrierung()
    fahrten = [dict(f) for f in _DB["fahrten"]]
    ladungen = [dict(l) for l in _DB["ladungen"]]
    _korrigieren(fahrten, ladungen, kal)
    kal = dict(kal, wb=_kalibrierung(_DB["fahrten"], ladungen)["wb"])
    lad = _ladungen_auswerten(kal, ctx, ladungen)
    fahr = _fahrten_auswerten(kal, ctx, fahrten, lad)
    tank = _tankungen_auswerten(ctx.get("annahme"))
    return {"kal": kal, "ladungen": lad, "fahrten": fahr, "tankungen": tank}


def _drin(t, monat, ab):
    if t is None:
        return False
    if monat:
        return _monat(t) == monat
    if ab is not None:
        d = _dt(t)
        return d is not None and d >= ab
    return True


def _ts(t_iso):
    d = _dt(t_iso)
    return d.timestamp() if d is not None else 0.0


def _summe(a, monat=None, ab=None):
    """Kennzahlen für einen Monat („JJJJ-MM“), ab einem Zeitpunkt oder (beides leer) für alles."""
    fs = [f for f in a["fahrten"] if _drin(f.get("t0"), monat, ab)]
    ls = [l for l in a["ladungen"] if _drin(l.get("t0"), monat, ab)]
    km = sum([f["km"] for f in fs])
    km_kwh = sum([f["km"] for f in fs if f.get("kwh") is not None])
    kwh = sum([f["kwh"] for f in fs if f.get("kwh") is not None])
    km_eur = sum([f["km"] for f in fs if f.get("eur") is not None])
    eur_f = sum([f["eur"] for f in fs if f.get("eur") is not None])
    geladen = sum([l["kwh_wert"] for l in ls if l.get("kwh_wert") is not None])
    netz = sum([l["netz_kwh"] for l in ls if l.get("netz_kwh") is not None])
    sonne = sum([l["sonne_kwh"] for l in ls if l.get("sonne_kwh") is not None])
    firma = sum([l["kwh_wert"] for l in ls if l.get("firma") and l.get("kwh_wert") is not None])
    sonst = geladen - netz - sonne - firma
    ladekosten = sum([l["eur"] for l in ls if l.get("eur") is not None])
    ohne = len([l for l in ls if l.get("eur") is None and l.get("kwh_wert")])
    sk = sum([l["kwh_seit"] for l in ls if l.get("kwh_seit") is not None])
    skm = sum([l["km_seit"] for l in ls if l.get("kwh_seit") is not None])
    mg = {"fahrten": len(fs), "km": km, "kwh_akku": _r(kwh, 1),
          "verbrauch_akku": _r(kwh / km_kwh * 100.0, 1) if km_kwh > 0 else None,
          "fahrkosten": _r(eur_f, 2), "eur_100": _r(eur_f / km_eur * 100.0, 2) if km_eur >= 10 else None,
          "ladungen": len(ls), "geladen_kwh": _r(geladen, 1), "netz_kwh": _r(netz, 1), "sonne_kwh": _r(sonne, 1),
          "firma_kwh": _r(firma, 1), "unterwegs_kwh": _r(max(sonst, 0.0), 1), "ladekosten": _r(ladekosten, 2),
          "ohne_preis": ohne, "verbrauch_steckdose": _r(sk / skm * 100.0, 1) if skm >= 10 else None,
          "steckdose_km": skm}
    ts = [t for t in a["tankungen"] if _drin(t.get("datum"), monat, ab)]
    iv = [t for t in ts if t.get("intervall_km")]
    ikm = sum([t["intervall_km"] for t in iv])
    il = sum([t["intervall_l"] for t in iv])
    ieur = sum([t["intervall_eur"] for t in iv])
    astra = {"tankungen": len(ts), "liter": _r(sum([_zahl(t.get("liter"), 0) for t in ts]), 2),
             "eur": _r(sum([_zahl(t.get("eur"), 0) for t in ts]), 2), "km": ikm,
             "l100": _r(il / ikm * 100.0, 2) if ikm > 0 else None,
             "eur100": _r(ieur / ikm * 100.0, 2) if ikm > 0 else None,
             "luecken": len([t for t in ts if t.get("luecke")]),
             "luecken_km": sum([t["luecke"]["km"] for t in ts if t.get("luecke")])}
    return {"mg": mg, "astra": astra}


def _aus_fahrt(f):
    v = f.get("von") or {}
    n = f.get("nach") or {}
    return {"id": f["id"], "start": f.get("t0"), "ende": f.get("t1"), "ca": bool(f.get("ca")),
            "von": f.get("von_text"), "nach": f.get("nach_text"), "von_eigen": f.get("von_name") or "",
            "nach_eigen": f.get("nach_name") or "", "von_key": f.get("von_key"), "nach_key": f.get("nach_key"),
            "von_lat": v.get("lat"), "von_lon": v.get("lon"), "nach_lat": n.get("lat"), "nach_lon": n.get("lon"),
            "km_start": f.get("odo0"), "km_ende": f.get("odo1"), "km": f.get("km"),
            "akku_start": f.get("soc0"), "akku_ende": f.get("soc1"), "akku_verbraucht": f.get("akku_verbraucht"),
            "kwh": f.get("kwh"), "kwh_quelle": f.get("kwh_quelle"), "kwh_100": f.get("kwh_100"),
            "eur": f.get("eur"), "eur_je_pct": f.get("eur_je_pct"), "fahrer": f.get("fahrer") or "",
            "notiz": f.get("notiz") or "", "laden_dazwischen": bool(f.get("laden_dazwischen")),
            "akku_start_geschaetzt": bool(f.get("soc0_geschaetzt"))}


def _aus_ladung(l):
    o = l.get("ort") or {}
    return {"id": l["id"], "art": l.get("art"), "erkannt": bool(l.get("erkannt")), "start": l.get("t0"),
            "ende": l.get("t1"), "angesteckt": l.get("angesteckt"), "abgesteckt": l.get("abgesteckt"),
            "ort": l.get("ort_text"), "ort_key": l.get("ort_key"), "ort_eigen": l.get("ort_name") or "",
            "lat": o.get("lat"), "lon": o.get("lon"), "km_stand": l.get("odo"), "akku_vor": l.get("soc_vor"),
            "akku_nach": l.get("soc_nach"), "akku_plus": l.get("plus"), "kwh": l.get("kwh_wert"),
            "kwh_quelle": l.get("kwh_quelle"), "sonne_pct": l.get("sonne_pct"), "netz_kwh": l.get("netz_kwh"),
            "sonne_kwh": l.get("sonne_kwh"), "preis_kwh": l.get("preis"), "preis_quelle": l.get("preis_quelle"),
            "eur": l.get("eur"), "dc": bool(l.get("dc")), "firma": bool(l.get("firma")),
            "km_seit": l.get("km_seit"), "akku_seit": l.get("akku_seit"), "kwh_seit": l.get("kwh_seit"),
            "verbrauch_seit": l.get("verbrauch_seit"), "verbrauch_einfach": l.get("verbrauch_einfach"),
            "notiz": l.get("notiz") or "", "preis_eingetragen": l.get("preis_kwh"), "betrag_eingetragen": l.get("betrag"),
            "kwh_eingetragen": l.get("kwh_eingetragen"), "akku_nach_geschaetzt": bool(l.get("nach_geschaetzt"))}


def _aus_ladung_kurz(l, sonne_preis):
    """Kurzform einer Ladung für die Summen der Karte: Ort, kWh, Netz/Sonne und Kosten (Sonne extra)."""
    sk = l.get("sonne_kwh")
    se = _r(float(sk) * sonne_preis, 2) if (sk is not None and l.get("preis_quelle") == "Netz/Sonne") else 0.0
    return {"t": l.get("t0"), "art": l.get("art"), "firma": bool(l.get("firma")), "kwh": l.get("kwh_wert"),
            "netz_kwh": l.get("netz_kwh"), "sonne_kwh": sk, "eur": l.get("eur"), "sonne_eur": se,
            "pq": l.get("preis_quelle") or ""}


def _aus_tankung(t):
    return {"id": t["id"], "datum": t.get("datum"), "km_stand": t.get("km"), "liter": t.get("liter"),
            "preis_l": t.get("preis_l"), "eur": t.get("eur"), "voll": bool(t.get("voll", True)),
            "notiz": t.get("notiz") or "", "preis_quelle": t.get("preis_quelle") or "", "km_seit": t.get("km_seit"),
            "l100": t.get("l100"), "eur100": t.get("eur100"), "intervall_km": t.get("intervall_km"),
            "intervall_l": t.get("intervall_l"), "beleg": t.get("beleg") or "", "luecke": t.get("luecke"),
            "geschaetzt": bool(t.get("geschaetzt")), "km_geschaetzt": bool(t.get("km_geschaetzt"))}


def _offen_text(ctx=None):
    z = _Z
    teile = []
    f = z.get("fahrt")
    if f is not None:
        teile.append("Fahrt läuft seit " + _hm(f.get("t0")))
    lu = z.get("laden_u")
    if lu is not None:
        wo = "unterwegs"
        if ctx is not None:
            n = _ort_text(lu.get("ort"), "", ctx["zl"], ctx["heim"])[0]
            if n and n != "unbekannt":
                wo = n
        teile.append("lädt seit " + _hm(lu.get("t0")) + " · " + wo + " · " + _pct(lu.get("soc_vor")) + " → " +
                     _pct(lu.get("soc_max")))
    lh = z.get("laden_h")
    if lh is not None:
        teile.append("an der Wallbox seit " + _hm(lh.get("t0")))
    return ", ".join(teile)


def _hm(t_iso):
    d = _dt(t_iso)
    return d.strftime("%H:%M") if d is not None else "?"


def _pct(x):
    return "?" if x is None else str(int(round(float(x)))) + "%"


def _monate(a):
    m = [_monat(f.get("t0")) for f in a["fahrten"]] + [_monat(l.get("t0")) for l in a["ladungen"]]
    m = m + [str(t.get("datum") or "")[:7] for t in a["tankungen"]] + [_jetzt().strftime("%Y-%m")]
    return sorted(list(set([x for x in m if x])), reverse=True)


def _neue_db():
    return {"version": 1, "angelegt": _iso(_jetzt()), "fahrten": [], "ladungen": [], "tankungen": [], "orte": [],
            "zonenpreise": dict(ZONENPREISE_START), "geo": {}, "einstellungen": dict(EINSTELLUNGEN_START),
            "aenderung": 0}


def _leerer_zustand():
    return {"ruhe": None, "fahrt": None, "laden_u": None, "laden_h": None}


def _werte_zu(reihen, zeiger, T):
    v = {}
    for eid in QUELLEN:
        r = reihen.get(eid) or []
        i = zeiger.get(eid, -1)
        while i + 1 < len(r) and r[i + 1][0] <= T:
            i = i + 1
        zeiger[eid] = i
        j = i
        while j >= 0 and str(r[j][1]) in UNGUELTIG:
            j = j - 1
        v[eid] = [r[j][1], r[j][2] or {}] if j >= 0 else [None, {}]
    return v


def _nachspielen(v_roh, ctx):
    """Verlauf (wie von _verlauf_holen) mit derselben Logik wie live durchspielen – läuft nativ in einem
    eigenen Thread, damit Home Assistant dabei nicht hängt."""
    reihen = {}
    for eid in QUELLEN:
        lst = []
        for x in v_roh.get(eid) or []:
            d = _dt(x[0])
            if d is not None:
                lst.append([d, x[1], x[2]])
        reihen[eid] = sorted(lst, key=lambda e: e[0])
    ereignisse = []
    vorher = None
    for x in reihen[UPD]:
        if str(x[1]) in UNGUELTIG or x[1] == vorher:
            continue
        vorher = x[1]
        ereignisse.append([x[0] + datetime.timedelta(seconds=5), 1, "mg", None])
    vorher = None
    for x in reihen[WP_AUTO]:
        if str(x[1]) in UNGUELTIG or x[1] == vorher:
            continue
        vorher = x[1]
        ereignisse.append([x[0], 0, "wb", x[1]])
    ereignisse = sorted(ereignisse, key=lambda e: [e[0], e[1]])
    z = _leerer_zustand()
    zeiger = {}
    neu = []
    for e in ereignisse:
        v = _werte_zu(reihen, zeiger, e[0])
        if e[2] == "mg":
            s = _baue_datenstand(v)
            if s is not None:
                neu = neu + _schritt(z, s)
        else:
            neu = neu + _wallbox(z, e[3], _iso(e[0]), _wb_messung(v, ctx))
    return neu, z


def _liste_n(a, m, ctx, alle=False):
    m = m or _jetzt().strftime("%Y-%m")
    monate = _monate(a)
    uebersicht = []
    for x in monate:
        s = _summe(a, x)
        uebersicht.append({"monat": x, "mg": s["mg"], "astra": s["astra"]})
    e = _DB.get("einstellungen") or {}
    zonenpreise = []
    for k in sorted(list((_DB.get("zonenpreise") or {}).keys())):
        zonenpreise.append({"key": k, "name": _zone_name(k, ctx["zl"]), "preis_kwh": _DB["zonenpreise"][k]})
    for p in _DB.get("orte") or []:
        zonenpreise.append({"key": "ort:" + p["id"], "name": p["name"], "preis_kwh": p.get("preis_kwh")})
    aus = {
        "ok": True, "monat": m, "monate": monate,
        "fahrten": [_aus_fahrt(f) for f in reversed(a["fahrten"]) if _monat(f.get("t0")) == m],
        "ladungen": [_aus_ladung(l) for l in reversed(a["ladungen"]) if _monat(l.get("t0")) == m],
        "tankungen": [_aus_tankung(t) for t in reversed(a["tankungen"])],
        "summe_monat": _summe(a, m), "summe_gesamt": _summe(a), "uebersicht": uebersicht,
        "offen": _offen_text(ctx), "kalibrierung": a["kal"],
        "einstellungen": {"sonne_ct": round(_zahl(e.get("sonne_eur_kwh"), 0.08) * 100, 1),
                          "adressen_osm": bool(e.get("adressen_osm")), "strompreis_ct": round(ctx["strompreis"] * 100, 1),
                          "benzinpreis": round(ctx["benzinpreis"], 3)},
        "ortpreise": zonenpreise, "orte": _DB.get("orte") or [], "version": int(_DB.get("aenderung", 0)),
        "seit": _DB.get("angelegt")}
    if alle:
        sp = _zahl(e.get("sonne_eur_kwh"), 0.08)
        aus["ladungen_alle"] = [_aus_ladung_kurz(l, sp) for l in a["ladungen"]]
    return aus


def _ja(x):
    return str(x).strip().lower() in ["true", "1", "on", "ja", "yes"]


def _tsd(x):
    return "{:,}".format(int(x)).replace(",", ".")


def _datum_de(d):
    try:
        x = datetime.date.fromisoformat(str(d)[:10])
        return x.strftime("%d.%m.%Y")
    except ValueError:
        return str(d)


def _setzen(e, k, v):
    if v:
        e[k] = v
    else:
        e.pop(k, None)


def _setzen_zahl(e, k, v):
    s = str(v).strip().replace(",", ".")
    if s == "" or s.lower() == "none":
        e.pop(k, None)
        return
    x = float(s)
    if x < 0:
        raise ValueError("Wert darf nicht negativ sein")
    e[k] = round(x, 4)


def _ort_anlegen(name, lat, lon, radius, preis):
    basis = "".join([c if c.isalnum() else "_" for c in str(name).lower()])[:30] or "ort"
    ids = [p["id"] for p in _DB.get("orte") or []]
    i = basis
    n = 2
    while i in ids:
        i = basis + "_" + str(n)
        n = n + 1
    p = {"id": i, "name": str(name), "lat": float(lat), "lon": float(lon), "radius": float(radius)}
    if preis is not None:
        p["preis_kwh"] = float(preis)
    _DB.setdefault("orte", []).append(p)
    return p
