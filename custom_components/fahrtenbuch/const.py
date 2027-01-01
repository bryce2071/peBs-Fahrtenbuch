"""Konstanten der Integration Fahrtenbuch."""

from __future__ import annotations

DOMAIN = "fahrtenbuch"
NAME = "Fahrtenbuch"
VERSION = "1.22.0"
REPO = "https://github.com/bryce2071/peBs-ha-fahrtenbuch"

# Daten: <config>/fahrtenbuch/ (dieselben Dateien wie in der früheren Pyscript-Fassung)
ORDNER = "fahrtenbuch"
DATEI = "fahrtenbuch.json"  # Fahrten, Ladungen, Tankungen, Orte, Preise, Einstellungen
ZUSTAND_DATEI = "zustand.json"  # Erkennungszustand (laufende Fahrt, Ladung …)
SICHERUNGEN = 14  # tägliche Sicherung sicherung-JJJJ-MM-TT.json beim ersten Speichern des Tages
BELEGE_DATEI = "ladebelege.json"  # schon gelesene Laderechnungen
BELEGE_STATUS_DATEI = "ladebelege_status.json"  # Vorschläge, offene Ladungen, zuletzt eingetragen
TANKBELEGE_DATEI = "tankbelege.json"  # Stand je Tankbeleg (Paperless, erkannte Werte)
TANKBELEGE_ORDNER = "belege"  # Fotos und PDFs der Tankbelege (nicht unter www/)

# Tankbelege: Hochladen aus der Karte, Ablage und Texterkennung in Paperless-ngx (falls eingerichtet)
TANKBELEG_URL = "/api/fahrtenbuch/beleg"
TANKBELEG_MAX_BYTES = 15 * 1024 * 1024
PAPERLESS_DOMAIN = "paperless_ngx"
PAPERLESS_ABSTAND_S = 3.0  # so oft nachsehen, ob Paperless fertig ist
PAPERLESS_WARTEN_S = 300  # so lange höchstens auf Paperless warten
PAPERLESS_SUCHE = "super OR diesel OR liter OR tankstelle OR zapfsäule"  # tankbelege_erkunden ohne Suche
# Neue Tankbelege in Paperless finden (z. B. E-Belege der Tankstellen-App) und als Tankung vorschlagen
TANKBELEG_SUCHE_START_S = 120  # erste Suche nach dem Start
TANKBELEG_SUCHE_MIN = 20  # danach so oft
TANKBELEG_SUCHE_TAGE_ERST = 14  # allererste Suche: so viele Tage zurück, danach 3
TANKBELEG_SUCHE_TAGE = 3
TANKBELEG_VORSCHLAG_TAGE = 60  # so lange bleibt ein Beleg ohne Tankung als Vorschlag
# Ältere Belege (Datum laut Beleg bzw. Paperless) werden nur noch an eine passende Tankung gehängt, nicht mehr als neue
# Tankung vorgeschlagen – z. B. alte Tankquittungen, die peBs Assistent beim Durchsehen des Altbestands schickt (1.13.2)
TANKBELEG_ALTER_TAGE = 60
TANKBELEG_UPLOAD_VORSCHLAG_MIN = 10  # hochgeladener Beleg ohne gespeicherte Tankung: ab dann Vorschlag
TANKBELEG_GEPRUEFT_MAX = 500  # so viele geprüfte Paperless-Dokumente merken
TANKBELEG_DUBLETTEN_MAX = 30  # ab 1.17.0: gemerkte Meldungen „war eine Dublette“

# Abgleich mit dem Konto (peBs Kontoauszüge) und Entscheidungen im peBs Assistent (assistent.py)
KONTO_DOMAIN = "pebs_kontoauszuege"
KONTO_DIENST = "buchungen"
KONTO_KATEGORIEN = ("Mobilität/Tanken", "Mobilitaet/Tanken")  # je nach Schreibweise im Finanzguru-Export
KONTO_TAGE = 60  # so weit zurück werden Tankzahlungen angeboten
KONTO_CACHE_S = 300  # so lange gelten die gelesenen Abbuchungen
KONTO_DATEI = "kontoabgleich.json"  # verworfene Abbuchungen (nur Kennung und Prüfsumme)
KONTO_VERWORFEN_TAGE = 120  # so lange wird ein „kein Tankbeleg“ gemerkt

# Anzeige
SENSOR = "sensor.fahrtenbuch"
BELEGE_SENSOR = "sensor.ladebelege"
SIGNAL_AKTUALISIERT = f"{DOMAIN}_aktualisiert"

# Karte (wird auf allen Dashboards automatisch geladen)
STATIC_URL = "/fahrtenbuch_dateien"
KARTE_DATEI = "fahrtenbuch-karte.js"
KARTE_URL = f"{STATIC_URL}/{KARTE_DATEI}?v={VERSION}"

# Adressen über OpenStreetMap (Nominatim: höchstens 1 Anfrage pro Sekunde, eigene Kennung)
NOMINATIM_URL = "https://nominatim.openstreetmap.org/reverse"
AGENT = f"HomeAssistant-Fahrtenbuch/{VERSION} (+{REPO})"
GEO_ABSTAND_S = 1.2
GEO_ZEITLIMIT_S = 10
ADRESSEN_NACHHOLEN_MAX = 60

# Zeitplan und Wartezeiten
ZEIT_TAEGLICH = (0, 4)  # Stunde, Minute: speichern (Sicherung des Tages) und Sensoren neu berechnen
ZEIT_BELEGE = (7, 20)  # Laderechnungen suchen
MG_PAUSE_S = 5  # neue Fahrzeugdaten: so lange auf weitere Werte warten
WB_ABGESTECKT_S = 3  # Wallbox meldet „kein Auto“: so lange auf die letzten Zählerstände warten
# Zustände „Auto angeschlossen“ der Wallbox, die „abgesteckt“ bedeuten (neben „no car“)
WB_GETRENNT = ("no car", "disconnected", "not_connected", "not connected", "unplugged")
BELEGE_START_S = 90  # nach dem Start
BELEGE_MAIL_S = 60  # nach einer neuen Rechnungsmail (Ereignis imap_content)
BELEGE_MAX_NEU = 40  # so viele neue Rechnungen je Suche
VERLAUF_TAGE = 10  # erster Start: so viele Tage aus dem Verlauf übernehmen
VERLAUF_TAGE_MAX = 30

# Optionen der Integration
OPT_NAME_E = "name_e"  # Anzeigename des E-Autos
OPT_NAME_V = "name_v"  # Anzeigename des Verbrenners (Tankungen von Hand)
OPT_FAHRER_AA = "fahrer_aa"  # Fahrer, wenn sein Android Auto verbunden ist
OPT_HEIM = "heim_zonen"
OPT_FIRMA_ZONE = "firma_zone"  # Zone mit kostenlosem Laden (z. B. beim Arbeitgeber)
OPT_FIRMA_NAME = "firma_name"
OPT_STROM_ENTITAET = "strompreis_entitaet"  # ct/kWh
OPT_STROM_CT = "strompreis_ct"
OPT_BENZIN_ENTITAET = "benzinpreis_entitaet"  # €/l
OPT_BENZIN_EUR = "benzinpreis_eur"
OPT_ANNAHME_ENTITAET = "annahme_entitaet"  # l/100 km des Verbrenners, bis zwei Volltankungen da sind
OPT_ANNAHME_L100 = "annahme_l100"
OPT_AUS = "geparkt"  # Zustände der Zündung, die „geparkt“ bedeuten (kommagetrennt)
OPT_BELEGE = "ladebelege"  # Laderechnungen aus Gmail lesen
OPT_IMAP = "imap_eintrag"  # Eintrag der IMAP-Integration (Gmail)

STANDARD = {
    OPT_NAME_E: "E-Auto",
    OPT_NAME_V: "Verbrenner",
    OPT_FAHRER_AA: "",
    OPT_HEIM: ["zone.home"],
    OPT_FIRMA_ZONE: "",
    OPT_FIRMA_NAME: "Arbeit",
    OPT_STROM_ENTITAET: "",
    OPT_STROM_CT: 30.0,
    OPT_BENZIN_ENTITAET: "",
    OPT_BENZIN_EUR: 1.80,
    OPT_ANNAHME_ENTITAET: "",
    OPT_ANNAHME_L100: 0.0,
    OPT_AUS: "off, accessory",
    OPT_BELEGE: False,
    OPT_IMAP: "",
}

# Energie-Rollen: Werte in Wh werden in kWh umgerechnet
ENERGIE_ROLLEN = ("cnt", "wb_zaehler", "wb_sitzung", "evcc_energie")
# Pflicht-Rollen (ohne sie lässt sich keine Fahrt erkennen)
PFLICHT_ROLLEN = ("upd", "odo", "soc", "pm", "tracker")

# Dienste (fahrtenbuch.<name>)
DIENSTE = (
    "liste",
    "tanken",
    "aendern",
    "ort_benennen",
    "loeschen",
    "einstellungen",
    "nachtragen",
    "neu_aufbauen",
    "status",
    "ladebelege_suchen",
    "ladebelege_uebernehmen",
    "ladebelege_erkunden",
    "tankbelege_erkunden",
    "tankbelege_suchen",
    "tankbelege_verwerfen",
    "assistent_offen",
    "assistent_entscheiden",
    "verbund_suchen",
    "verbund_korrektur",
)
NUR_ANTWORT = ("status", "ladebelege_erkunden", "tankbelege_erkunden", "assistent_offen", "verbund_suchen")

# Frühere Pyscript-Fassung (pyscript/fahrtenbuch.py, pyscript/ladebelege.py): solange sie läuft, wartet die Integration
PYSCRIPT_DIENSTE = (("pyscript", "fahrtenbuch_liste"), ("pyscript", "ladebelege_suchen"))
PYSCRIPT_BELEGE_SPEICHER = "pyscript.ladebelege_speicher"
