"""Laderechnungen aus dem Postfach lesen und den Ladungen unterwegs zuordnen (ohne Home Assistant).

1:1 aus der früheren Pyscript-Fassung (ladebelege.py):
- Gesucht wird per IMAP in „Alle Nachrichten“ (Gmail-Suche X-GM-RAW) nach Laderechnungen der letzten 75 Tage.
  Gelesen wird nur mit BODY.PEEK: nichts wird als gelesen markiert, verschoben oder gelöscht.
- Erkannt werden EnBW mobility+ (Monatsrechnung mit allen Ladevorgängen), Chargemap (Sammelrechnung, ohne kWh)
  und Einzelbelege wie Ladecloud (Start, Ende, Lademenge, Gesamt). PDF-Anhänge liest pypdf.
- Abgleich: Jeder Ladevorgang gehört zur Ladung, deren Start am nächsten liegt (2 h vorher bis 30 min nach dem
  Ende). Passen auch die kWh (±35 %, mind. 3 kWh) – oder gibt es ohne kWh genau einen Vorgang höchstens 1,5 h
  neben dem Start –, gilt der Betrag als sicher, sonst als Vorschlag.
"""

from __future__ import annotations

import datetime
import re

SUCHE = (
    "has:attachment newer_than:75d (from:enbw.com OR from:chargemap.com OR from:ladecloud.de OR "
    "((rechnung OR invoice OR beleg OR quittung OR receipt) (ladevorgang OR kwh OR charging OR ladesaeule OR ladepunkt)))"
)
MONATE = {"januar": 1, "februar": 2, "märz": 3, "maerz": 3, "april": 4, "mai": 5, "juni": 6, "juli": 7,
          "august": 8, "september": 9, "oktober": 10, "november": 11, "dezember": 12}
ANBIETER = {"enbw": "EnBW mobility+", "chargemap": "Chargemap", "ladecloud": "Ladecloud", "ionity": "Ionity",
            "tesla": "Tesla", "shellrecharge": "Shell Recharge", "plugsurfing": "Plugsurfing", "elli": "Elli",
            "maingau": "Maingau", "aral": "Aral pulse", "ewe-go": "EWE Go", "lidl": "Lidl", "kaufland": "Kaufland",
            "fastned": "Fastned", "allego": "Allego"}
PRIVAT = ["gmail.", "googlemail.", "web.de", "gmx.", "t-online.", "outlook.", "hotmail.", "yahoo.", "icloud.", "posteo."]
# Neue Rechnungsmail (Ereignis imap_content der IMAP-Integration)?
ABSENDER_RE = re.compile(r"enbw|chargemap|ladecloud")
BETREFF_RE = re.compile(r"rechnung|beleg|quittung|invoice|receipt")


# ---------------------------------------------------------------- Rechnungen lesen

def _zahl_de(s):
    s = str(s).strip().replace(" ", "").replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    return float(s)


def _zeit_de(s):
    s = re.sub(r"\s+", " ", str(s or "").replace(",", " ")).strip()
    for f in ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M"):
        try:
            return datetime.datetime.strptime(s, f).astimezone().isoformat()
        except Exception:  # noqa: BLE001
            pass
    return None


def _anbieter_name(domain):
    for k, v in ANBIETER.items():
        if k in domain:
            return v
    if any([p in domain for p in PRIVAT]):
        return "weitergeleitete Rechnung"
    teile = domain.split(".")
    return (teile[-2] if len(teile) >= 2 else domain).capitalize()


def _enbw(t):
    """EnBW mobility+ Monatsrechnung: Blöcke „Nr TT.MM.JJJJ Adresse … Ladestart … Ladeende … Details“."""
    sitz = []
    for b in re.split(r"\n(?=[ \t]*\d{1,3} \d{2}\.\d{2}\.\d{4} )", "\n" + t):
        kopf = re.match(r"\s*(\d{1,3}) (\d{2}\.\d{2}\.\d{4}) ([^\n]+)", b)
        ms = re.search(r"Ladestart:\s*(\d{2}\.\d{2}\.\d{4} \d{1,2}:\d{2}(?::\d{2})?)", b)
        if not kopf or not ms:
            continue
        me = re.search(r"Ladeende:\s*(\d{2}\.\d{2}\.\d{4} \d{1,2}:\d{2}(?::\d{2})?)", b)
        vor = b.split("Ladestart")[0]
        kwh = None
        mk = re.search(r"Ladekosten f\S*r ([\d.,]+) kWh", b) or re.search(r"([\d.,]+) kWh", vor)
        if mk:
            kwh = _zahl_de(mk.group(1))
        eur = None
        betraege = [_zahl_de(x) for x in re.findall(r"(\d{1,4},\d{2})\s*€", vor)]
        if betraege:
            eur = max(betraege)
        else:
            ct = sum([_zahl_de(x) for x in re.findall(r"=\s*([\d.,]+)\s*ct", b)])
            if ct > 0:
                eur = round(ct / 100.0, 2)
        sitz.append({"start": _zeit_de(ms.group(1)), "ende": _zeit_de(me.group(1)) if me else None,
                     "kwh": kwh, "eur": eur, "ort": kopf.group(3).strip()[:60]})
    return sitz


def _chargemap(t):
    """Chargemap: „Ladevorgang durchgeführt am <Tag> 14 Juli 2026 am 22:33 / Ort / netto … (MwSt)“."""
    sitz = []
    muster = (r"Ladevorgang durchgef\S+ am \S+ (\d{1,2})\.? (\S+) (\d{4}) (?:am|um) (\d{1,2}):(\d{2})\s*\n"
              r"([^\n]*)\n\s*([\d.,]+)\s*€[^\n]*\n\s*\(([\d.,]+)\s*€\)")
    for m in re.finditer(muster, t):
        mon = MONATE.get(m.group(2).lower().strip("."))
        if not mon:
            continue
        try:
            start = datetime.datetime(int(m.group(3)), mon, int(m.group(1)), int(m.group(4)), int(m.group(5))).astimezone()
        except Exception:  # noqa: BLE001
            continue
        sitz.append({"start": start.isoformat(), "ende": None, "kwh": None,
                     "eur": round(_zahl_de(m.group(7)) + _zahl_de(m.group(8)), 2), "ort": m.group(6).strip(" -")[:60]})
    return sitz


def _einzeln(t):
    """Einzelbeleg (z. B. Ladecloud): Start, Ende, Lademenge, Gesamt (netto, MwSt, brutto)."""
    if not re.search(r"(?i)lade|charg", t):
        return []
    dz = r"(\d{2}\.\d{2}\.\d{4},? \d{1,2}:\d{2}(?::\d{2})?)"
    ms = re.search(r"(?:Start|Beginn|Ladebeginn|Ladestart)\s*:?\s*" + dz, t)
    if not ms:
        return []
    me = re.search(r"(?:Ende|Ladeende)\s*:?\s*" + dz, t)
    mk = re.search(r"(?:Lademenge|Energie|Menge|Verbrauch)\s*:?\s*([\d.,]+)\s*kWh", t) or re.search(r"([\d.,]+)\s*kWh", t)
    eur = None
    mg = re.search(r"Gesamt[^\n€]*?([\d.,]+)\s*€\s+([\d.,]+)\s*€\s+([\d.,]+)\s*€", t)
    if mg:
        eur = _zahl_de(mg.group(3))
    else:
        mb = re.search(r"(?:Gesamtbetrag|Rechnungsbetrag|Gesamt|Summe|Total|zu zahlen)[^\n€]*?([\d.,]+)\s*€", t, re.I)
        if mb:
            eur = _zahl_de(mb.group(1))
    if eur is None:
        return []
    return [{"start": _zeit_de(ms.group(1)), "ende": _zeit_de(me.group(1)) if me else None,
             "kwh": _zahl_de(mk.group(1)) if mk else None, "eur": eur, "ort": ""}]


def belege_holen(zugang, suche, bekannte, max_neu):
    """Rechnungen per IMAP holen (blockierend). zugang = {server, port, user, pw}; bekannte = schon gelesene UIDs.
    Rückgabe {"uids": alle Treffer, "neu": {uid: {datum, anbieter, sitzungen}}}."""
    import email  # noqa: PLC0415
    from email.header import decode_header, make_header  # noqa: PLC0415
    from email.utils import parseaddr, parsedate_to_datetime  # noqa: PLC0415
    import html as html_mod  # noqa: PLC0415
    import imaplib  # noqa: PLC0415
    from io import BytesIO  # noqa: PLC0415

    def dek(x):
        try:
            return str(make_header(decode_header(x or "")))
        except Exception:  # noqa: BLE001
            return str(x or "")

    def pdf_text(daten):
        try:
            import pypdf  # noqa: PLC0415

            r = pypdf.PdfReader(BytesIO(daten))
            return "\n".join([(p.extract_text() or "") for p in r.pages[:12]])
        except Exception:  # noqa: BLE001
            return ""

    bek = set(bekannte or [])
    M = imaplib.IMAP4_SSL(zugang["server"], zugang["port"], timeout=60)
    try:
        M.login(zugang["user"], zugang["pw"])
        ordner = "INBOX"
        _typ, liste = M.list()
        for z in liste or []:
            zs = z.decode("utf-8", errors="replace") if isinstance(z, bytes) else str(z)
            if "\\All" in zs:
                m = re.search(r'"([^"]+)"\s*$', zs)
                if m:
                    ordner = m.group(1)
        M.select('"' + ordner + '"', readonly=True)
        _typ, daten = M.uid("SEARCH", "X-GM-RAW", '"' + suche.replace('"', "") + '"')
        uids = [u.decode() for u in ((daten[0] or b"").split() if daten else [])]
        neu = {}
        for uid in reversed(uids):
            if uid in bek or len(neu) >= max_neu:
                continue
            _typ, d = M.uid("FETCH", uid, "(BODY.PEEK[])")
            roh = None
            for teil in d or []:
                if isinstance(teil, tuple) and len(teil) > 1:
                    roh = teil[1]
            if roh is None:
                continue
            msg = email.message_from_bytes(roh)
            _name, adr = parseaddr(msg.get("From", ""))
            domain = adr.split("@")[-1].lower() if "@" in adr else ""
            try:
                datum = parsedate_to_datetime(msg.get("Date")).astimezone().isoformat()
            except Exception:  # noqa: BLE001
                datum = ""
            pdfs = []
            texte = []
            for part in msg.walk():
                if part.is_multipart():
                    continue
                ct = part.get_content_type()
                fn = dek(part.get_filename()) if part.get_filename() else ""
                if ct == "application/pdf" or fn.lower().endswith(".pdf"):
                    pdfs.append(pdf_text(part.get_payload(decode=True) or b""))
                elif ct in ("text/plain", "text/html") and not fn:
                    t = (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", errors="replace")
                    if ct == "text/html":
                        t = re.sub(r"(?is)<(script|style).*?</\1>", " ", t)
                        t = re.sub(r"(?is)<br\s*/?>|</p>|</tr>|</div>|</li>", "\n", t)
                        t = html_mod.unescape(re.sub(r"(?s)<[^>]+>", " ", t))
                    texte.append(t)
            pdf_t = "\n".join(pdfs)
            anbieter = _anbieter_name(domain)
            if "enbw" in domain:
                sitz = _enbw(pdf_t)
            elif "chargemap" in domain:
                sitz = _chargemap(pdf_t)
            else:
                sitz = _einzeln(pdf_t) or _einzeln("\n".join(texte))
            neu[uid] = {"datum": datum, "anbieter": anbieter, "sitzungen": sitz}
        return {"uids": uids, "neu": neu}
    finally:
        try:
            M.logout()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------- Abgleich

def _abgleich(ladungen, belege, schon):
    def dt(s):
        try:
            d = datetime.datetime.fromisoformat(str(s))
            return d if d.tzinfo else d.astimezone()
        except Exception:  # noqa: BLE001
            return None
    sitz = []
    gesehen = set()
    for uid in sorted(belege.keys(), key=lambda u: int(u) if str(u).isdigit() else 0):
        b = belege[uid]
        for s in b.get("sitzungen") or []:
            eur = s.get("eur")
            kwh = s.get("kwh")
            t = dt(s.get("start") or "")
            if t is None or not eur or eur <= 0 or (kwh is not None and kwh < 0.5):
                continue
            k = (t.strftime("%Y%m%d%H%M"), round(float(eur), 2))
            if k in gesehen:
                continue
            gesehen.add(k)
            sitz.append({"start": t, "kwh": kwh, "eur": float(eur), "ort": s.get("ort") or "",
                         "anbieter": b.get("anbieter") or "", "beleg": (b.get("datum") or "")[:10]})
    fenster = []
    for l in ladungen:  # noqa: E741
        t0 = dt(l.get("start") or "")
        if t0 is None:
            continue
        t1 = dt(l.get("ende") or "") or t0
        fenster.append((l, t0, max(t0, t1)))
    zu = {}
    for s in sitz:
        best = None
        for (l, t0, t1) in fenster:  # noqa: E741
            if t0 - datetime.timedelta(hours=2) <= s["start"] <= t1 + datetime.timedelta(minutes=30):
                d = abs((s["start"] - t0).total_seconds())
                if best is None or d < best[0]:
                    best = (d, l["id"])
        if best is not None:
            zu.setdefault(best[1], []).append(s)
    erg = []
    for (l, t0, _t1) in fenster:  # noqa: E741
        if not l.get("offen"):
            continue
        e = dict(l)
        kand = sorted(zu.get(l["id"]) or [], key=lambda s: s["start"])
        if not kand:
            e["status"] = "offen"
            erg.append(e)
            continue
        mit = [s["kwh"] for s in kand if s["kwh"] is not None]
        kwh = round(sum(mit), 2) if len(mit) == len(kand) else None
        eur = round(sum([s["eur"] for s in kand]), 2)
        fb = l.get("kwh")
        passt = kwh is not None and fb is not None and abs(kwh - fb) <= max(3.0, 0.35 * fb)
        nah = abs((kand[0]["start"] - t0).total_seconds()) <= 5400
        sicher = (passt or (kwh is None and nah and len(kand) == 1)) and l["id"] not in schon
        e.update({"status": "sicher" if sicher else "vorschlag", "beleg_kwh": kwh, "beleg_eur": eur,
                  "anbieter": kand[0]["anbieter"], "beleg_datum": kand[0]["beleg"], "beleg_ort": kand[0]["ort"],
                  "vorgaenge": len(kand), "beleg_start": kand[0]["start"].isoformat()})
        erg.append(e)
    return erg


# ---------------------------------------------------------------- Anzeige

def _k(x, n=2):
    if x is None:
        return "?"
    return format(float(x), "." + str(n) + "f").replace(".", ",")


def _wann(iso):
    try:
        return datetime.datetime.fromisoformat(str(iso)).strftime("%d.%m. %H:%M")
    except Exception:  # noqa: BLE001
        return str(iso or "")[:16]


def _datum(iso):
    try:
        return datetime.datetime.fromisoformat(str(iso)).strftime("%d.%m.%Y")
    except Exception:  # noqa: BLE001
        return str(iso or "")[:10]


def zeile(e):
    return _wann(e.get("start")) + " · " + (e.get("ort") or "unterwegs")


def markdown(attrs, fehler=""):
    """Text für sensor.ladebelege (Attribut md) – wie in der Pyscript-Fassung."""
    erledigt = attrs.get("erledigt") or {}
    vorschlaege = attrs.get("vorschlaege") or []
    offen = attrs.get("offen") or []
    teile = []
    if fehler:
        teile.append("⚠️ " + fehler)
    if vorschlaege:
        z = ["**Bitte prüfen** – die Rechnung passt nicht eindeutig:"]
        for e in vorschlaege:
            mehr = (", " + str(e.get("vorgaenge")) + " Ladevorgänge") if (e.get("vorgaenge") or 1) > 1 else ""
            z.append("- " + zeile(e) + ": " + (e.get("anbieter") or "") + " " +
                     ((_k(e.get("beleg_kwh"), 1) + " kWh = ") if e.get("beleg_kwh") else "") + "**" + _k(e.get("beleg_eur")) + " €**" +
                     " (Fahrtenbuch " + _k(e.get("kwh"), 1) + " kWh" + mehr + ")")
        teile.append("\n".join(z))
    if offen:
        z = ["**Noch keine Rechnung gefunden:**"]
        for e in offen:
            z.append("- " + zeile(e) + " (" + _k(e.get("kwh"), 1) + " kWh" + (", Schnelllader" if e.get("dc") else "") + ")")
        teile.append("\n".join(z))
    neu = sorted(list(erledigt.values()), key=lambda x: x.get("zeit", ""), reverse=True)[:4]
    if neu:
        z = ["**Zuletzt eingetragen:**"]
        for e in neu:
            z.append("- ✅ " + zeile(e) + ": " + _k(e.get("beleg_eur")) + " € (" + (e.get("anbieter") or "") + ")")
        teile.append("\n".join(z))
    if not vorschlaege and not offen and not fehler:
        teile.insert(0, "Alle Ladungen unterwegs haben einen Preis. 👍")
    if offen:
        teile.append("_EnBW schickt die Monatsrechnung meist in der ersten Woche des Folgemonats. "
                     "Ich schaue bei jeder neuen Rechnungsmail und täglich um 7:20 nach und trage passende Preise selbst ein._")
    fuss = "Gelesene Rechnungen: " + str(attrs.get("rechnungen") or 0)
    if attrs.get("anbieter"):
        fuss = fuss + " (" + ", ".join(attrs.get("anbieter")) + ")"
    if attrs.get("stand"):
        fuss = fuss + " · zuletzt gesucht " + _wann(attrs.get("stand"))
    teile.append("_" + fuss + "_")
    return "\n\n".join(teile)


def notiz(e):
    """Notiz für eine aus der Rechnung eingetragene Ladung."""
    return "Preis aus Rechnung " + (e.get("anbieter") or "") + (" vom " + _datum(e["beleg_datum"]) if e.get("beleg_datum") else "")
