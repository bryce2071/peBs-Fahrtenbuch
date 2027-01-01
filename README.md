# Fahrtenbuch für Home Assistant

Fahrtenbuch mit Verbrauchsermittlung: Die **Fahrten und Ladungen des E-Autos** erkennt Home Assistant
selbst – aus den Entitäten der Fahrzeug-Integration, der Wallbox und optional evcc. Die **Tankungen eines
Verbrenners** trägst du beim Tanken in der Karte ein. Daraus entstehen Verbrauch und Kosten je 100 km, ein
**Kostenvergleich E-Auto ↔ Verbrenner** und Summen der geladenen Energie nach Ort und Kosten.

*English: A trip logbook with consumption tracking for Home Assistant. Trips and charging sessions of the electric
car are detected automatically from your vehicle integration, wallbox and (optionally) evcc; refuelings of a
combustion car are entered by hand – optionally with a photo of the fuel receipt, which is filed in Paperless-ngx
and read automatically. You get consumption and cost per 100 km, a cost comparison EV vs. combustion car and sums
of charged energy per place and cost. Optionally, prices of public charging sessions are taken from charging
invoices in Gmail. German user interface.*

Alle Einstellungen der Karte lassen sich ab 1.22.0 im Karten-Editor von Home Assistant in Feldern ändern.

## Funktionen

- **Fahrten (E-Auto):** Eine Fahrt ist alles zwischen zwei Ruhezuständen (Zündung aus), bei dem der km-Stand
  gestiegen ist. Start und Ziel: Zone, selbst benannter Ort oder – nur wenn eingeschaltet – Adresse über
  OpenStreetMap, sonst „unterwegs, X km von zuhause“. Je Fahrt km-Stand, Akku vorher/nachher, Energie (aus dem
  Verbrauchszähler des Autos, sonst Akku-% × kWh je %), kWh/100 km und Kosten; Fahrer, Notiz, eigene Namen.
- **Ladungen zuhause:** Wallbox-Sitzung vom Anstecken bis zum Abstecken, kWh vom Zähler der Wallbox,
  Sonnenanteil von evcc. **Unterwegs:** über den Ladestecker des Autos, kWh geschätzt (gemessen an den Ladungen
  zuhause). Je Ladung auch der Verbrauch seit der letzten Ladung (ab Steckdose).
- **Kosten:** Netzstrom mit deinem Strompreis, Sonnenstrom mit einem eigenen Wert (Standard 8 ct =
  entgangene Einspeisevergütung), ein Ort mit **kostenlosem Laden** (z. B. beim Arbeitgeber), andere Ladeorte
  mit gemerktem oder eingetragenem Preis. Fahrtkosten nach dem gleitenden Durchschnittspreis des Akkuinhalts.
- **Verbrenner:** Tankungen mit Datum, km-Stand, Litern und Preis; Verbrauch nach der Volltank-Methode. Bis zwei
  Volltankungen da sind, rechnet der Vergleich mit einem angenommenen Verbrauch.
- **Fehlender Tankbeleg (ab 1.19.0):** Passen zwischen zwei Volltankungen die Liter nicht zu den Kilometern (unter 70 %
  des üblichen Verbrauchs, mindestens 10 l zu wenig), zählt der Zeitraum vorerst nicht mit und das Fahrtenbuch fragt nach:
  passende Abbuchung nachtragen, ohne Beleg nachtragen, nicht mitrechnen oder „Stimmt so“.
- **Tankbelege:** In der Tanken-Maske „Foto vom Beleg“ oder „Bild oder PDF“ wählen. Der Beleg hängt dann an der
  Tankung (in der Liste mit Beleg-Symbol, beim Bearbeiten zum Ansehen). Ist die Integration **Paperless-ngx**
  eingerichtet, legt das Fahrtenbuch den Beleg dort ab („Tankbeleg <Auto> <Datum>“), liest aus dem erkannten Text
  Liter, €/l und Betrag (nach Rabatten wie ClubSmart der bezahlte Betrag) – bei neuen Tankungen auch Datum und
  Tankstelle – und trägt sie in die Maske ein. Gespeicherte
  Tankungen ändert es nie selbst; beim Bearbeiten gibt es dafür „Werte übernehmen“.
- **Tankbelege aus Paperless:** Neue Dokumente in Paperless (z. B. die E-Belege der Tankstellen-App, die per Mail in
  Paperless landen) liest das Fahrtenbuch alle 20 Minuten. Passt ein Beleg zu einer Tankung ohne Beleg (±1 Tag, gleiche
  Liter), wird er dort angehängt; sonst steht er im Tab „Tanken“ als **Vorschlag** – antippen, km-Stand eintragen,
  speichern. Auch ein hochgeladener Beleg, dessen Tankung nicht gespeichert wurde, erscheint dort. Vorschläge lassen
  sich verwerfen (in Paperless bleiben sie). Als Tankbeleg zählt ein Dokument nur, wenn Liter × €/l den Betrag ergibt
  und „l“ an der Menge oder „€/l“ am Preis steht (ab 1.13.1) – ein Faktor 1,000 in einer Lohnabrechnung, „kg x €/kg“
  auf einem Kassenbon oder kWh beim Laden zählen nicht. Belege, die älter als 60 Tage sind (z. B. aus dem Altbestand,
  den peBs Assistent durchsieht), hängt es nur an eine passende Tankung; eine neue Tankung schlägt es dafür nicht vor
  (ab 1.13.2).
- **Abgleich mit dem Konto (optional):** Ist die Integration [peBs Kontoauszüge](https://github.com/bryce2071/peBs-ha-kontoauszuege)
  installiert, zeigt der Tab „Tanken“ die Tankzahlungen der letzten 60 Tage, zu denen keine Tankung passt (Betrag auf
  5 Cent, Datum ±3 Tage; jede Tankung deckt eine Zahlung) – antippen öffnet die Maske mit Datum, Betrag und
  Tankstelle, es fehlen nur Liter und km-Stand; ✕ heißt „kein Tankbeleg“ (z. B. Waschanlage, Shop, anderes Auto).
  Passt eine Zahlung zu einem Tankbeleg ohne Tankung, gehört sie zu diesem Beleg. **Regeln** („Zahlungen an …
  bis … € sind kein Tankbeleg“) verwerfen wiederkehrende kleine Zahlungen (Waschanlage, Shop) von selbst; bei
  mehreren kleinen Zahlungen an denselben Empfänger schlägt das Fahrtenbuch eine vor (im peBs Assistent), einzelne
  lassen sich als Ausnahme wiederherstellen. Gespeichert werden von den Kontodaten nur, welche Zahlungen verworfen
  wurden (Kennung und Prüfsumme), dazu die Regeln (`kontoabgleich.json`).
- **Mit [peBs Assistent](https://github.com/bryce2071/peBs-ha-assistent) (optional):** „+ Tanken“ und „Beleg hochladen“
  springen in den Upload des Assistenten (mit Link zurück); Paperless liest den Beleg, das Fahrtenbuch schlägt die
  Tankung vor. Neue Tankbelege und Tankzahlungen ohne Eintrag stehen im Tab „Tanken“ nur als Hinweis – antippen
  öffnet den Assistenten, gefiltert auf diese Einträge; eingetragen oder verworfen wird dort. „ohne Beleg“ öffnet
  die Maske direkt. Ohne den Assistenten bleibt alles in dieser Karte.
- **Laderechnungen (optional):** Für Ladungen unterwegs ohne Preis sucht das Fahrtenbuch in Gmail nach
  Laderechnungen (EnBW mobility+, Chargemap, Einzelbelege z. B. von Ladecloud) und trägt eindeutige Beträge selbst
  ein; unsichere Treffer erscheinen als Vorschlag.
- **Karte** `custom:fahrtenbuch-karte` mit den Tabs Fahrten, Laden, Tanken, Übersicht und Summen (je Tag, Monat
  oder Jahr, nach Ort oder Kosten) – wird von der Integration automatisch geladen.
- **Sensoren** für eigene Automationen und Dashboards (siehe unten).
- Beim allerersten Start übernimmt das Fahrtenbuch die letzten 10 Tage aus dem Verlauf von Home Assistant;
  fehlende Einträge lassen sich später jederzeit „aus dem Verlauf nachtragen“.

## Voraussetzungen

- Home Assistant 2025.1 oder neuer.
- Eine Fahrzeug-Integration für das E-Auto mit diesen Entitäten:
  Zeitpunkt der letzten Abfrage (ändert sich bei neuen Daten), km-Stand, Akkustand in %, Zündung/Betriebszustand
  und Standort (Device-Tracker). Optional: Verbrauch seit dem letzten Laden (kWh), Ladestatus (Text, „DC“ =
  Schnellladen), Ladestecker steckt.
- Optional eine Wallbox-Integration mit dem Zustand „Auto angeschlossen“ – entweder als Text (`charging`,
  `ready` oder `complete` = angesteckt; `no car`, `disconnected`, `unplugged` = abgesteckt) oder als Binärsensor
  (an = angesteckt) –, dazu Gesamtzähler und Energie der aktuellen Verbindung (kWh oder Wh). Optional evcc für den
  Sonnenanteil.
- Für Laderechnungen die IMAP-Integration mit einem Gmail-Konto (App-Passwort).
- Zum Auslesen von Tankbelegen die Integration Paperless-ngx; deren Benutzer muss Dokumente hochladen dürfen.

## Installation

1. **Einstellungen → Marketplace → ⋮ → Benutzerdefinierte Repositories** und
   `https://github.com/bryce2071/peBs-ha-fahrtenbuch` als **Integration** hinzufügen.
2. „Fahrtenbuch“ installieren und Home Assistant neu starten.
3. **Einstellungen → Geräte & Dienste → Integration hinzufügen → Fahrtenbuch** und die drei Seiten ausfüllen:
   - **Fahrzeug:** Namen der Autos (so heißen sie in Karte und Sensoren) und die Entitäten des E-Autos.
     Optional ein Binärsensor „Android Auto verbunden“ mit dem Namen des Fahrers, der dann bei Fahrten
     eingetragen wird.
   - **Wallbox:** die Entitäten der Wallbox und von evcc (alles optional).
   - **Orte & Kosten:** Zuhause-Zonen, Zone mit kostenlosem Laden und ihr Name, Strom- und Benzinpreis (Helfer
     oder fester Wert), angenommener Verbrauch des Verbrenners, die Zustände der Zündung, die „geparkt“ bedeuten
     (Standard `Off, Accessory, off`), und ob Laderechnungen gelesen werden sollen.
4. Karte auf ein Dashboard legen:

   ```yaml
   type: custom:fahrtenbuch-karte
   personen: [Anna, Ben]   # Fahrer zum Antippen (optional)
   ```

Alles lässt sich später unter **Fahrtenbuch → Konfigurieren** ändern.

## Sensoren

| Entität | Inhalt |
| --- | --- |
| `sensor.fahrtenbuch` | Kurzüberblick als Text; Attribute u. a. `monat`, `gesamt`, `letzte_30_tage` (Summen), `offen` (laufende Fahrt/Ladung), `letzte_fahrt`, `kalibrierung` (kWh je Akku-%), `version` |
| `sensor.fahrtenbuch_<e-auto>_verbrauch` | kWh/100 km ab Steckdose, letzte 30 Tage |
| `sensor.fahrtenbuch_<e-auto>_kosten` | €/100 km, letzte 30 Tage |
| `sensor.fahrtenbuch_<verbrenner>_verbrauch` | l/100 km (Volltank-Methode) |
| `sensor.fahrtenbuch_<verbrenner>_kosten` | €/100 km |
| `sensor.ladebelege` | nur mit Laderechnungen: Zahl der Vorschläge; Attribut `md` mit dem Text für eine Markdown-Karte |

`<e-auto>` und `<verbrenner>` sind die Namen aus der Einrichtung in Kleinbuchstaben.

## Dienste

`fahrtenbuch.liste`, `tanken`, `aendern`, `ort_benennen`, `loeschen`, `einstellungen`, `nachtragen`,
`neu_aufbauen`, `status` sowie `ladebelege_suchen` (mit Probelauf), `ladebelege_uebernehmen` und
`ladebelege_erkunden` (zeigt erkannte Rechnungen, ändert nichts), `tankbelege_erkunden` (sucht Belege in
Paperless und zeigt, was erkannt würde; ändert nichts), `tankbelege_suchen` (neue Tankbelege jetzt suchen, mit
Probelauf; mit `paperless_id` nur dieses Dokument, mit `erzwingen` auch unsicher gelesen) und `tankbelege_verwerfen`.
Beschreibungen stehen unter **Entwicklerwerkzeuge → Aktionen**.

### Entscheidungen im peBs Assistent

`fahrtenbuch.assistent_offen` (Antwort) liefert die offenen Einträge in Gruppen – `tankbelege` (Belege ohne Tankung)
und `tankzahlungen` (Abbuchungen ohne Eintrag) – je Eintrag mit `id`, `datum`, `titel`, `unter`, `betrag`,
`hinweis`, `felder` (km, liter, betrag, datum, voll; Typ, Pflicht, Wert) und `aktionen` (eintragen, verwerfen,
hochladen). Vorschläge für Regeln stehen als Eintrag mit `art: "vorschlag"` oben in `tankzahlungen` (Aktionen regel
mit `wer`/`bis`, regel_nein), angelegte Regeln mit `art: "regel"` unter `verworfen` (regel_loeschen). `fahrtenbuch.assistent_entscheiden` mit `gruppe`, `id`, `aktion` (eintragen, verwerfen,
wiederherstellen), `werte` und `trotzdem` setzt die Entscheidung um; Rückfragen zum km-Stand kommen als
`{"ok": false, "frage": true, "fehler": "…"}`. Der Assistent zeigt so jede peBs-Integration an, die diese beiden
Dienste anbietet. Gruppe `luecken` (ab 1.19.0): Einträge „Fehlt eine Tankung …?“ mit den Aktionen `zahlung:<Buchung>`
(Abbuchung nachtragen), `nachtragen` (mit `betrag` oder `liter`, `datum`), `aus`, `stimmt` und – unter `verworfen` – `neu`.

## Daten und Datenschutz

- Alle Einträge liegen nur in deinem Home Assistant unter `/config/fahrtenbuch/` (`fahrtenbuch.json`,
  `zustand.json`, tägliche Sicherung `sicherung-JJJJ-MM-TT.json` für 14 Tage) – nie in diesem Repository.
- Adressen über **OpenStreetMap** sind aus, bis du sie in den Einstellungen der Karte (Zahnrad rechts über der Karte) einschaltest; dann gehen
  die Koordinaten von Orten ohne Zone und ohne eigenen Namen an nominatim.openstreetmap.org (höchstens eine
  Anfrage pro Sekunde, Ergebnisse werden gemerkt).
- **Laderechnungen** werden nur gelesen (IMAP `BODY.PEEK`): nichts wird als gelesen markiert, verschoben oder
  gelöscht. Die Zugangsdaten bleiben in der IMAP-Integration; das Fahrtenbuch speichert sie nicht und gibt sie
  nirgends aus. Gelesene Rechnungen merkt es sich in `/config/fahrtenbuch/ladebelege.json`.
- **Tankbelege** liegen unter `/config/fahrtenbuch/belege/` (nicht unter `www/`) und sind nur angemeldet abrufbar
  (`/api/fahrtenbuch/beleg/…`); ihr Stand steht in `tankbelege.json`. Zu Paperless gehen sie mit dem Zugang der
  Integration Paperless-ngx, den das Fahrtenbuch weder speichert noch ausgibt. Verworfene, ersetzte oder mit ihrer
  Tankung gelöschte Belege und Vorschläge, die 60 Tage liegen bleiben, werden gelöscht – in Paperless bleiben sie.

## Umstieg von der Pyscript-Fassung

Die Integration nutzt dieselben Dateien unter `/config/fahrtenbuch/` und dieselben Entitäts-IDs.

1. Integration installieren (siehe oben), noch nicht einrichten.
2. `pyscript/fahrtenbuch.py` und `pyscript/ladebelege.py` löschen, die Dashboard-Ressource
   `/local/fahrtenbuch-karte.js` entfernen und Home Assistant neu starten. Solange die Pyscript-Fassung läuft,
   wartet die Integration.
3. Integration einrichten. Die Karte bleibt, wie sie ist; Knöpfe, die `pyscript.ladebelege_suchen` oder
   `pyscript.ladebelege_uebernehmen` aufrufen, auf `fahrtenbuch.ladebelege_suchen` bzw.
   `fahrtenbuch.ladebelege_uebernehmen` umstellen.

## Lizenz

MIT

## Haftungsausschluss

Privates Hobbyprojekt – kostenlos und ohne Gewähr. Die Nutzung erfolgt auf eigene Gefahr; prüfe Ergebnisse und
Einstellungen selbst, bevor du dich darauf verlässt.

*Private hobby project, provided free of charge and without any warranty – use at your own risk.*
