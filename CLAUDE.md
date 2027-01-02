# Hinweise für Claude

## Überblick

Domain `fahrtenbuch`, Karte `custom:fahrtenbuch-karte`, Daten in `<config>/fahrtenbuch/`.

- E-Auto: Fahrten und Ladungen automatisch aus den Entitäten der Fahrzeug-Integration, dazu Wallbox und auf Wunsch evcc.
- Summen: geladene kWh bzw. bezahlte € je Tag, Monat und Jahr nach Ladeort oder nach Kosten (Tab „Summen“).
- Verbrenner: Tankungen von Hand, Verbrauch nach der Volltank-Methode, Kostenvergleich mit dem E-Auto.
- Tankbelege als Foto/PDF, Ablage und Texterkennung über Paperless-ngx; Ladepreise aus Laderechnungen im Postfach.
- Tankzahlungen laut Konto ohne Eintrag: eintragen oder verwerfen (im peBs Assistenten).

## Thema → Datei

Zuerst hier nachsehen und nur die genannten Dateien öffnen. Pfade unter `custom_components/fahrtenbuch/`; „Karte“ =
`frontend/fahrtenbuch-karte.js`. „Einstieg“ sind Klassen und Funktionen
zum Suchen mit `grep`. Kommt eine Funktion dazu oder zieht sie um, Überblick und Tabelle mitpflegen.

| Thema | Dateien | Einstieg |
| --- | --- | --- |
| Fahrten, Ladungen und Verbrauch erkennen und auswerten | `logik.py` | `_fahrt_beginn`, `_fahrt_ende`, `_laden_u_ende`, `_wallbox`, `_auswerten_n` |
| Zündung „geparkt“ und DC-Laden aus den Zustandswerten erkennen | `logik.py`, `kern.py`, `const.py` | `_geparkt`, `_ist_dc`, `AUS`, `OPT_AUS` |
| Ablauf, Speichern, Dienste, Nachtragen aus dem Verlauf | `kern.py` | `FahrtenbuchKern`, `_erstimport`, `_nach_aenderung` |
| Tankungen und ihre Auswertung | `logik.py` | `_tankungen_auswerten` |
| Fehlt ein Tankbeleg? (Gruppe „luecken“) | `logik.py`, `assistent.py`, Karte | `_luecken`, `_luecke_eintrag`, `_luecke`, `_km_schaetzen`, `lueckenVon` |
| Ladeorte und Preise je Ort | `logik.py` | `_ort_von`, `_ortpreis`, `_ort_anlegen` |
| Tankbeleg hochladen, Paperless, Suche nach neuen Belegen | `tankbelege_ablauf.py` | `Tankbelege`, `hochladen`, `suchen`, `_passende_tankung`, `_zu_alt` |
| Werte aus dem Text eines Tankbelegs, was als Tankbeleg zählt | `tankbelege.py` | `werte_lesen`, `_dreiklang`, `_tankung_moeglich`, `_rabatt` |
| Laderechnungen aus dem Postfach | `belege.py`, `belege_ablauf.py` | `belege_holen`, `Ladebelege`, `_eintragen` |
| Tankzahlungen laut Konto, Regeln | `konto.py` | `tankzahlung`, `zuordnen`, `regel_vorschlaege` |
| „Zu entscheiden“ im peBs Assistenten | `assistent.py` | `Entscheidungen`, `offen`, `entscheiden` |
| Bezüge für den peBs-Verbund | `verbund.py` | `suchen` |
| Sensoren | `sensor.py` | `FahrtenbuchSensor`, `LadebelegeSensor` |
| Dateien, Sicherung | `speicher.py` | `daten_schreiben`, `letzte_sicherung` |
| Einrichtung und Optionen | `config_flow.py` | `async_step_wallbox`, `async_step_orte` |
| Summen je Tag, Monat und Jahr (Tab „Summen“) | Karte, `logik.py` | `summenHtml`, `summen`, `ladungAnteile`, `SICHTEN`, `_aus_ladung_kurz` |
| Karte: Tankbeleg, Dialoge | Karte |  |
| Karte: Einstellungen (blauer Bereich hinter dem Zahnrad) | Karte | `einstellungenHtml`, `_plZeichnen`, `_esAnlegen`, `_esKlick`, `_esFeld`, `_einstellungenSpeichern` |
| ✕ zum Leeren in Eingabe- und Suchfeldern (gemeinsamer Baustein) | Karte | `PebsLeeren`, `PebsLeeren.anbinden` |

Karte: Die Abschnitte stehen als Kommentar im Code (`grep -n -- "// ---"`), z. B. „Tankbeleg“, „Summen je Tag, Monat und Jahr“, „Dialoge“.

Tests: `python -m pytest -q tests`.

## Versionsnummern und Releases

- Umbenannt am 28.12.2026: Das Repo hieß bis dahin `peBs-Fahrtenbuch`. GitHub leitet alte Adressen weiter; der Marketplace
  behält in Home Assistant Ordner, Domain und Karten-Adresse unverändert – dort heißt also nichts neu.
- Jede Änderung an `custom_components/` bekommt eine neue Versionsnummer `x.y.z`: Fehlerbehebung → z, neue Funktion → y, große Umstellung → x.
- Die Nummer steht an diesen Stellen und muss überall gleich sein:
  - `custom_components/fahrtenbuch/manifest.json` („version“)
  - `custom_components/fahrtenbuch/const.py` (`VERSION`)
  - `custom_components/fahrtenbuch/frontend/fahrtenbuch-karte.js` (`FBK_VERSION`)
- Nach dem Push auf `main` legt die Action „Release“ (`.github/workflows/release.yml`) Tag und GitHub-Release mit dieser Nummer an (ohne „v“, z. B. `1.4.0`). Die Commit-Texte seit dem letzten Release werden zu den Release-Notes, die Home Assistant im Update-Dialog zeigt – deshalb als Betreff „x.y.z: Was ist neu“ und darunter kurz auf Deutsch, was sich ändert.
- Ohne neue Nummer gibt es kein Release, und der Marketplace in Home Assistant bietet kein Update an; die Action schlägt dann fehl. Tags und Releases nicht von Hand anlegen oder verschieben.
- In Home Assistant installieren: warten, bis GitHub das Release in der Liste zeigt (`gh api repos/bryce2071/peBs-ha-fahrtenbuch/releases --jq '.[0].tag_name'` ergibt `x.y.z`; das dauert manchmal einige Minuten, vorher sieht es der Marketplace nicht), dann im Marketplace `update_information` und `download` für dieses Repo, danach Home Assistant neu starten.

## Erklärungen in der Karte

- Jede neue oder geänderte Funktion auch in den zugeklappten Erklärungen der Karte beschreiben – „Wichtig zu wissen“ (`hilfeAllgemeinHtml`) und „So funktioniert's“ des Tabs (`hilfeTabHtml`) –, damit man sie später nachlesen kann.
- Auf jeder beteiligten Seite: Nutzt eine Funktion eine andere peBs-Integration (z. B. Hochladen über den peBs Assistenten), auch dort in deren Karte erklären.
- Baustein (Modul-Funktion) `hilfeHtml(m, key, titel, punkte, nachsatz)`: `<details class="pebs-hilfe" data-hilfe="…">`, leere Punkte fallen weg; Aufgeklapptes bleibt offen (`m.hilfeOffen`, Listener im Konstruktor). Eingebaut am 7.12.2026 (1.6.0).

## Zusammenspiel mit peBs Assistent

- Entscheidungen für den Assistenten (ab 1.7.0, gebaut am 7.12.2026): `assistent.py` (Dienste `assistent_offen`,
  `assistent_entscheiden`) und `konto.py` (Abgleich der Tankzahlungen aus peBs Kontoauszüge, reine Logik). Ändern sich
  Felder oder Antworten, in peBs Assistent (Karte, „Zu entscheiden“) und dessen README mitziehen.
- Die Karte springt mit `window.pebsAssistent.oeffnen` in den Assistenten („+ Tanken“, „Beleg hochladen“, Hinweise im
  Tab Tanken); ohne den Assistenten bleibt alles in der eigenen Karte (Maske, Listen, ✕ zum Verwerfen).
- `tankbelege_suchen` mit `paperless_id` und `erzwingen` nutzt der Assistent für Belege, die laut Upload bzw.
  Auswertung Tankbelege sind, aber nicht sicher lesbar. Mit `paperless_id` allein fragt er ab peBs Assistent 1.57.2
  bestätigte Tankbelege ab, die nicht in den letzten 3 Tagen nach Paperless kamen (z. B. Altbestand), mit `probelauf`
  sieht er nur nach (1.57.1). Die Texte in `ergebnis[].aktion` liest dort `logik.fahrtenbuch_aktion` – neue oder
  geänderte Texte (ab 1.13.2 „älter als 60 Tage (TT.MM.JJJJ) – nicht als Tankung vorgeschlagen“) dort mitziehen.
- Regeln „kein Tankbeleg“ (ab 1.8.0, gebaut am 7.12.2026; Anlass: mehrere kleine Zahlungen an dieselbe Tankstelle –
  Waschanlage, Shop): `konto.regel_vorschlaege` schlägt eine Regel vor, sobald ein Empfänger `REGEL_MIN_ANZAHL` offene
  Zahlungen bis `KLEIN_BIS` € hat (Eintrag `art: "vorschlag"`, Kennung `regel:<Empfänger normiert>`; Aktionen `regel`
  mit `wer`/`bis` und `regel_nein`); keine Regel reicht über `REGEL_MAX_BIS` €. Reihenfolge in `konto.zuordnen`: mit
  Tankung → von Hand verworfen → zu einem Tankbeleg → per Regel verworfen (außer `ausnahmen`) → offen. Angelegte Regeln
  stehen mit `art: "regel"` (Kennung `regel-ist:…`) unter `verworfen`; „Regel löschen“ holt ihre Zahlungen zurück,
  „Wiederherstellen“ einer per Regel verworfenen Zahlung legt eine Ausnahme an, „Nein danke“ merkt den Empfänger in
  `abgelehnt`. Gespeichert in `kontoabgleich.json` (`verworfen`, `regeln`, `ausnahmen`, `abgelehnt`; von Buchungen nur
  Kennung und Prüfsumme). Felder der Einträge: README, „Entscheidungen im peBs Assistent“.
- Öffentliches Repo: keine echten Beträge, Tankstellen, Konten oder Buchungstexte in Tests und Commits.

## Fehlt ein Tankbeleg? (ab 1.19.0)

- Wunsch des Nutzers (29.12.2026): Wurde getankt, ohne den Beleg aufzuheben, sind Verbrauch und Kosten je 100 km viel zu
  niedrig – das soll an Kilometern und Litern auffallen und den Schnitt nicht verfälschen.
- Erkennen: `logik._luecken` am Ende von `_tankungen_auswerten(annahme)`. Verbrauch eines Zeitraums (Volltankung bis
  Volltankung) unter `LUECKE_ANTEIL` (70 %) des üblichen (Median der anderen Zeiträume, gibt es keine: angenommener
  Verbrauch) und mindestens `LUECKE_MIN_L` (10) Liter zu wenig. Dann trägt die Tankung am Ende `luecke` (status offen|aus,
  km, liter, l100, soll, fehlt, von, bis), und `l100`, `eur100`, `intervall_*` sind leer – alle Summen lassen ihn weg.
- Entscheiden: Gruppe `luecken` in `assistent_offen` (Assistent und peBs Menü-Zahlen zeigen und zählen sie ohne Änderung
  dort). `aus`/`stimmt` stehen als `luecke_wahl` an der Tankung mit km und Litern des Zeitraums: Ändert sich eins davon,
  gilt die Wahl nicht mehr. `neu` nimmt sie zurück.
- Nachtragen legt eine Teilbetankung (`voll: false`) mit geschätztem km-Stand an (`km_geschaetzt`; `geschaetzt`, wenn auch
  Liter oder Betrag geschätzt sind): Bei der Volltank-Methode zählen nur die Liter, der km-Stand dient dem Einsortieren und
  zählt weder bei „+km“ noch bei der Rückfrage zum km-Stand. Vorgeschlagen werden Abbuchungen im Zeitraum, auch von Hand
  verworfene, aber keine per Regel verworfenen. Kommt der Beleg später, fragt `aehnliche_tankung` (gleicher Betrag, bis 4
  Tage), „Ja“ übernimmt die echten Liter.
- Tests: `tests/test_luecken.py`.

## Was als Tankbeleg zählt (ab 1.13.1 und 1.13.2)

- Anlass (18.12.2026): Bis 1.13.0 galt jedes Dokument aus Paperless als Tankbeleg, in dem Liter × Preis = Betrag aufging.
  Lohnabrechnungen (ein Faktor 1,000 und ein Betrag, der zweimal dasteht: x × 1,000 = x) und Kassenbons mit
  „kg x €/kg“ wurden so als Tankung vorgeschlagen.
- Ab 1.13.1 (`tankbelege.py`): Ein Dreiklang zählt nur mit ausdrücklicher Literangabe – „l“/„Liter“ an der Menge
  (`liter_e`; „Menge“ davor reicht nicht) oder „€/l“, „Preis/Liter“, „je Liter“ am Preis (`preis_je_l`; „x“ allein
  reicht nicht). Mit Faktor 1 (Preis 1,000 oder Menge 1,00) nur, wenn beides dasteht (`_tankung_moeglich`). Zahlen mit
  anderer Einheit dahinter (kg, Stk, kWh, h …, `_ANDERE_EINHEIT`) sind keine Liter; unter `LITER_MIN` (1 Liter) keine
  Tankung. `_einzeln` rechnet keinen Literpreis von genau 1,000 aus (Liter = Betrag). Erfundene Beispiele für alle
  Fehlerkennungen stehen in `tests/test_tankbelege.py` (`BONS`, ab „Ab 1.13.1“) – die Regeln nicht lockern, ohne sie
  laufen zu lassen.
- Ab 1.13.2 (`tankbelege_ablauf.py`, `suchen`): Ein Beleg, dessen Datum (laut Beleg, sonst Paperless) mehr als
  `TANKBELEG_ALTER_TAGE` (60) zurückliegt, wird nur an eine passende Tankung gehängt, nie als neue Tankung
  vorgeschlagen – auch nicht mit `erzwingen` (`_zu_alt`; Antwort „älter als 60 Tage (TT.MM.JJJJ) – nicht als Tankung
  vorgeschlagen“). Anlass: peBs Assistent sieht den Altbestand in Paperless durch und schickt dabei alte Quittungen.
- Prüfen ohne Dokumenttext: Dienst `tankbelege_erkunden` (Volltextsuche `suche`, ohne `mit_text`) zeigt je Dokument
  `werte.sicher` – so lässt sich nach einer Änderung an echten Paperless-Dokumenten nachsehen, ob Tankbelege noch und
  andere Dokumente nicht mehr erkannt werden.

## Zündung und Ladezustand erkennen (ab 1.4.2, MG SAIC 2.0.0)

- Anlass (5.12.2026): Seit MG SAIC 2.0.0 liefert die Fahrzeug-Integration Schlüssel statt englischer Texte – Zündung
  (`sensor.mg_zs_ev_power_mode`) `off`, `accessory`, `on`, `start`; Ladestatus (`sensor.mg_zs_ev_charging_status`) u. a.
  `charging_ac`, `charging_dc`, `connecting`, `plugged_in`, `charging_finished`, `unplugged`. Vorher kamen „Off“,
  „Charging (DC)“ usw.
- Geparkt: `_geparkt(pm)` vergleicht ohne Groß-/Kleinschreibung mit der Liste `AUS`, die `kern.py` aus der Option
  „geparkt“ füllt (`OPT_AUS`, kommagetrennt, Standard `off, accessory`, in der Einrichtung änderbar); jeder andere
  Zustand zählt als „fährt“. Beim Nutzer eingestellt: „Off, Accessory, off, accessory“ (alte und neue Schreibweise).
- DC-Laden: `_ist_dc(cs)` zerlegt den Ladestatus an allem, was kein Buchstabe und keine Ziffer ist, und sucht `dc` als
  eigenen Teil – passt zu `charging_dc` und zum alten „Charging (DC)“, nicht zu Wörtern, in denen „dc“ nur vorkommt.
- Tests: `tests/test_logik_zustaende.py`.

## Summen je Tag, Monat und Jahr (Tab „Summen“)

- Wunsch des Nutzers (26.11.2026, damals noch das Fahrtenbuch als Pyscript mit Karte 1.1.0; beim Umbau zur Integration
  übernommen): geladene kWh bzw. Kosten je Tag, Monat und Jahr, getrennt nach Ladeort und nach Kosten, als Diagramm
  und Tabelle.
- Zwei Sichten (`SICHTEN` in der Karte; Reihenfolge = Stapel von unten nach oben und Legende):
  - „Nach Ort“: kostenloser Ladeort (Name aus den Einstellungen, `NAMEN.firma`; ohne Namen entfällt die Spalte) /
    Zuhause (günstig) / Auswärts (ungünstig).
  - „Nach Kosten“: kostenlos (Sonne zuhause und der kostenlose Ladeort) / kostengünstig (Netzstrom zuhause) / teuer
    (auswärts bezahlt).
- Zeitraum Tag (die Tage des Monats oben) / Monat / Jahr (`summenAchse`), Maß kWh oder €. Die Auswahl merkt sich jedes
  Gerät (`localStorage` `fbk_aw`, geprüft mit `awPruefen`, Standard `AW_STANDARD`). Das Diagramm je Jahr erscheint
  erst, wenn es Ladungen aus mindestens zwei Jahren gibt.
- € = bezahlt (`ladungAnteile`): Sonnenstrom zählt hier 0 € (im Tab „Laden“ dagegen mit dem Wert aus den
  Einstellungen), der kostenlose Ladeort und Orte mit 0 € sind kostenlos. Ladungen ohne Preis zählen bei den kWh mit,
  bei den € nicht (`offen`; `kb` = kWh mit bekanntem Preis für den Durchschnittspreis).
- Daten: Dienst `fahrtenbuch.liste` mit `alle_ladungen: true` liefert `ladungen_alle` – alle Ladungen in Kurzform
  (`logik._aus_ladung_kurz`: `t`, `art`, `firma`, `kwh`, `netz_kwh`, `sonne_kwh`, `eur`, `sonne_eur`, `pq`). Die Karte
  holt sie beim Wechsel auf „Summen“ nach, wenn sie fehlen.
- Darstellung: gestapelte Säulen (`summenBlockHtml`; Antippen zeigt die Werte als Zettel zum Markieren und Kopieren,
  `_tipZeigen`) und Tabelle (`summenTabelleHtml`). Farben „Nach Ort“ wie die Ladeorte im Tab „Laden“, „Nach Kosten“ als
  Abstufungen eines Farbtons (hell = kostenlos, dunkel = teuer). Unter der Aufteilung „Weitergeben“ (Kopieren, Teilen,
  Als Aufgabe, Claude fragen).
- Erklärt zugeklappt unter „So funktioniert's“ im Tab „Summen“ (`hilfeTabHtml`).

## Position halten (gemeinsamer Baustein)

- `PebsPosition` steht vor den übrigen gemeinsamen Bausteinen und ist in allen peBs-Karten gleich (zuletzt aus peBs
  Einkäufe, Stand 28.12.2026) – Änderungen in allen Karten mitziehen. Eingebunden mit `PebsPosition.anbinden(this.shadowRoot)`
  direkt nach `attachShadow`: Was angetippt wurde, bleibt beim Neuzeichnen an seiner Stelle (verschwindet es, rückt das
  Nächste nach); ohne Tippen bleibt stehen, was oben im Bild ist. Eigenes Rollen, Mausrad, Tasten und eine Größenänderung
  des Bildes (Handy-Tastatur) beenden den Halt.
- Von selbst rollt die Karte nur über `PebsPosition.zeigen(el)`: nur so weit, dass der Anfang zu sehen ist
  (`{ ganz: true }`: das ganze Element, wenn es passt) – kein `scrollIntoView` mit `block: "start"`/`"center"`, nie von
  selbst ganz nach oben. `{ oben: true }` nur für Sprünge aus einer anderen Karte (Link mit Parameter).
- `PebsPosition` ab 1.15.1: fängt `wurzel.innerHTML = …` ab und hält die Höhe der Karte, bis die neue `ha-card` ihren
  Inhalt zeigt (Lit zeichnet erst im nächsten Microtask – vorher rollte die Seite beim Tippen ganz nach oben); beim
  Tippen gelten zuerst Elemente mit `data-…`/`id`, dann erst Klassen. Gleich in allen peBs-Karten (seit 24.12.2026).
- `PebsPosition` ab 1.18.2 (28.12.2026) wieder gleich wie in allen peBs-Karten (aus peBs Einkäufe): kennt „Weitere zeigen“-Knöpfe: Mit dem Attribut `data-pebs-weiter` am Knopf (bei Umschaltern nur zugeklappt) hält er fest, was über dem Knopf steht, und neue Zeilen wachsen nach unten.

## Mit zwei Fingern zoomen (ab 1.24, gemeinsamer Baustein)

- Wunsch des Nutzers vom 2.1.2027: jede angezeigte oder geöffnete Datei (PDF, Bild, Foto) mit zwei Fingern größer und kleiner
  ziehen – Regel für alle peBs-Karten, auch für neue Stellen, die eine Datei zeigen.
- Baustein `PebsZoom` (steht vor „✕ zum Leeren“, Beschreibung in seinem Kopf) – gleich in Geräteverwaltung, Garantieablaufliste,
  Krankenkassenleistungen, Fahrtenbuch, Hausanalyse, Medikamente (Dexcom-Teil) und News; Änderungen überall mitziehen. Der
  peBs Assistent hat seit 1.120.0 ein eigenes Verfahren (`_fingerZoom`) mit gleichem Verhalten: 50 bis 500 %, knapp neben
  100 % rastet es ein, die Stelle zwischen den Fingern bleibt stehen.
- Hier: Tankbeleg-Foto im Dialog, groß gestellt (`belegGross`) im Rahmen `.pebs-zb`.
- Erklärt zugeklappt unter „Wichtig zu wissen“ (Punkt „Mit zwei Fingern zoomen“).

## ✕ zum Leeren (ab 1.11.0, gemeinsamer Baustein)

- Wunsch des Nutzers (8.12.2026): in jedem Eingabe- und Suchfeld ein ✕ zum Löschen des Eingetippten. `PebsLeeren` in
  `custom_components/fahrtenbuch/frontend/fahrtenbuch-karte.js` steht vor „Markieren und kopieren“ und ist in allen peBs-Karten mit Eingabefeldern gleich (am 8.12.2026 in
  14 Repos eingebaut) – Änderungen in allen Karten mitziehen; für neue Karten unverändert aus einer bestehenden nehmen.
  Eingebunden mit `PebsLeeren.anbinden(this.shadowRoot)` direkt nach `new PebsMarkieren(…)`, das Fenster mit eigener Wurzel (`…attachShadow`, an `document.body`) ebenso mit `PebsLeeren.anbinden(root)`. Neue Felder brauchen nichts: Der Baustein kennzeichnet sie selbst (MutationObserver, Attribut `data-pebs-x`).
- Verhalten: Steht etwas im Feld, zeigt es rechts ein ✕ – in Suchfeldern immer (`type="search"` oder „such“, „search“,
  „filter“ in Name, Klasse, Platzhalter bzw. `data-*` → `data-pebs-x="suche"`), in anderen Feldern nur mit Fokus, am
  Rechner auch beim Darüberfahren. Schmale Felder (unter 110 px, `data-pebs-x-eng`) bekommen ein kleineres ✕,
  mehrzeilige eins oben rechts (links vom Rollbalken). Tipp aufs ✕: Feld leer, `input` sofort, `change` beim Verlassen
  des Felds wie beim Tippen – oder sofort, wenn es nicht ausgewählt war; ein nicht ausgewähltes Suchfeld bekommt dabei
  keinen Fokus (am Handy geht keine Tastatur auf). Strg+Z gleich danach holt den Text zurück.
- Technik: Das ✕ ist ein Hintergrundbild im Feld (kein zusätzliches Element, das Layout bleibt); der Tipp in seinen
  Bereich wird in der Capture-Phase der Wurzel abgefangen (`pointerdown`, `mousedown`, `click`). Felder ohne Platzhalter
  bekommen `placeholder=" "`, damit `:placeholder-shown` „leer“ erkennt.
- Seit 28.12.2026 (Version 1.18.1): Kommt kein `pointerdown` an, prüft `mousedown` den Tipp – am Handy schluckt der
  Griff zum Vergrößern niedriger Textfelder (unten rechts, für Finger rund 30 px groß) sonst die Berührung, nur
  `mousedown` und `click` kommen an. Das betraf vor allem niedrige Textfelder (etwa 2 Zeilen ohne `min-height`).
- Ohne ✕ bleiben Datum und Uhrzeit, Haken, Schieber und Dateiauswahl, schreibgeschützte Felder und Felder mit
  `data-pebs-x="aus"` – für Felder mit eigenem Knopf zum Leeren (hier keins).
- Erklärt zugeklappt unter „Wichtig zu wissen“ (Punkt „✕ zum Leeren“).

## peBs-Verbund (ab 1.15.0)

- Zentrale im peBs Assistenten (ab 1.69.0, Beschreibung dort in `docs/verbund.md`). `verbund.py` (ohne HA): Dienst
  `verbund_suchen` (nur Antwort) findet Tankungen zu `paperless:<Kennung>` (über den Tankbeleg der Tankung; Tankbelege
  noch ohne Tankung als `tankbeleg`) und zu `buchung:<Kennung>` (Abbuchung aus peBs Kontoauszüge, dieselbe Regel wie
  `konto.zuordnen` – `konto.tankungen_zu_buchungen`; nur mit den zuletzt geholten Tankzahlungen `Entscheidungen._bank`,
  es wird nichts neu geholt). Keine eigenen Einträge im Verbund (kein `verbund_eintraege`).
- „Zu entscheiden“ (`assistent.py`): Einträge tragen `bezuege` (Tankbeleg: `paperless:`, dazu `buchung:` der passenden
  Abbuchung; Tankzahlung: `buchung:`) – der peBs Assistent (ab 1.73.0) zeigt darunter „Dazu in anderen
  Integrationen“. Erklärt in „Wichtig zu wissen“ der Karte. Test: `tests/test_verbund.py`.

## Korrigieren aus dem peBs Assistenten (ab 1.16.0)

- Dienst `verbund_korrektur` (Vertrag: `docs/verbund.md` im Repo peBs-ha-assistent, Punkt 9; `aktion` stand | weg | zurueck |
  aendern | annehmen, `paperless_id`/`dokument`, `id`, `wert`). „War kein Tankbeleg“ nimmt einen Vorschlag zurück bzw. den Beleg von der Tankung (die Tankung bleibt). Code: `tankbelege_ablauf.korrektur`, abgelehnte Paperless-Kennungen in `suche.abgelehnt`.
  Die Karte des Assistenten zeigt die Knöpfe unter „Verarbeitet und weitergeleitet an“ – ändern sich Felder, dort mitziehen.

## Dubletten (Regel für alle peBs-Integrationen, festgelegt am 27.12.2026)

- Wunsch des Nutzers: Vor jedem automatischen Anlegen oder Übernehmen prüfen, ob es das schon gibt.
  - Sicher doppelt: das neue Exemplar von selbst weg, das ältere bleibt mit allem, was daran hängt. Nur eine Meldung
    „… war eine Dublette“ – keine Aufgabe, zählt nirgends mit –, mit „Zurückholen“, wo es geht.
  - Unsicher: eine Frage „Ist das doppelt?“ mit Ja und Nein und beiden Dokumenten bzw. Einträgen direkt darunter
    (nebeneinander, am Handy untereinander). Nur dann eine Aufgabe.
  - Anderes Datum, anderer Betrag, andere Nummer oder eine andere Person im Haushalt: kein Doppel, keine Frage.
- Dokumente (Paperless, Synology Drive) prüft und löscht nur peBs Assistent; hier geht es um die eigenen Einträge.
  Vorbild: Repo peBs-ha-assistent, `dubletten_logik.py`, `dubletten.py`, in der Karte `_dublettenHtml` und
  `_dubletteFrageHtml` (dort in der CLAUDE.md: „Dubletten ab“).
- Umgesetzt ab 1.17.0 für Tankbelege (`tankbelege_ablauf.py`, Abschnitt „Dubletten“): Beleg zu einer Tankung, die schon
  einen hat (`suchen`), oder mit gleichem Tag, Litern und Betrag (`_doppelt`, `_aufraeumen`) → weg und Meldung
  (`suche["dubletten"]`, `dubletten_meldungen`, `dublette_antwort`); Zurückgeholtes steht in `suche["nicht_doppelt"]`.
  Nur Betrag oder nur Liter gleich (`aehnliche_tankung`) → Frage mit Feld `paar` (`assistent._paar`, Aktion „ja“).
  Fahrten und Ladungen prüft `logik._ist_doppelt` schon beim Eintragen. Vertrag: `docs/verbund.md` im Repo
  peBs-ha-assistent, „Dubletten“.

## „Antworten“ im Baustein „Weitergeben“ (gemeinsamer Baustein, ab 1.14.0)

- Wunsch des Nutzers (20.12.2026): direkt unter Claudes Antwort antworten können, ohne woandershin zu springen.
- Unter der letzten beantworteten Rückfrage aus „Claude fragen“ steht „Antworten“ – das Feld öffnet sich genau dort
  (`fragenFormular(karte, k, auf)`), gesendet über `pebs_assistent.frage` mit `antwort_auf`; Claude sieht dabei Frage
  und Antwort davor. Erklärung zugeklappt in der Hilfe („Claude antworten (neu in 1.14)“). Abhaken durch Claude
  (`erledigen` → `<domain>.eintrag_erledigt`, peBs Assistent ab 1.68.0) gibt diese Karte nicht mit – ohne ändert sich
  nichts. Den Baustein in allen peBs-Karten gleich halten (Vorlage: eine aktuelle Karte, z. B. peBs Kontoauszüge).

## Fragen an Claude als orange Zahl (ab 1.18.0, Regel für alle peBs-Karten mit „Claude fragen“)

- Wunsch des Nutzers (27.12.2026): Alles, was er in Home Assistant in ein Claude-Feld eingibt, bekommt eine orange Zahl
  und zählt in jedem Bereich mit, wo das geht – vom Absenden, bis die Antwort gesehen ist.
- Der Baustein „Weitergeben“ (gleich in allen peBs-Karten, Stand peBs Assistent 1.97.0) schickt beim Fragen den Reiter
  mit (`pebsReiter()` der Karte) und hat die Helfer `claudeAnzahl` (je Eintrag, Schlüssel wie bei
  `PebsWeitergeben.knoepfe`), `claudeJeReiter` (Fragen ohne oder mit unbekanntem Reiter zählen beim angegebenen Reiter,
  so ergeben die Reiter zusammen alle Fragen der Karte), `claudeZahl` (orange mit Sprechblase, `.pebs-claude-zahl`) und
  `claudeNeu` (in `set hass`: neu zeichnen, wenn sich die Zahlen ändern). Daten: `sensor.pebs_assistent_in_arbeit`,
  Attribute `claude_schluessel` und `claude_reiter`. peBs Menü-Zahlen färbt die Zahl grau, wenn „Fragen an Claude“ der
  Karte nicht mitzählt.
- Hier: Weitergeben gibt es nur an Abschnitten (Vergleich, Strom je Monat, Monate, Summen) – deren Knopf „Claude fragen“ bekommt die Zahl von peBs Menü-Zahlen. Die Karte selbst zeigt die Zahl an den Reitern: Modell-Feld `claude(k)` (aus `claudeJeReiter`, ältere Fragen ohne Reiter bei „Fahrten“), `pebsReiter()` = `this._tab`, `set hass` zeichnet bei `claudeNeu` neu. Hilfe: erster Punkt in „Wichtig zu wissen“.
- Neue Einträge mit „Claude fragen“ bekommen die Zahl ebenso, neue Bereiche die Summe ihrer Einträge.

## Veröffentlichung: Lizenz, Haftungsausschluss, keine echten Daten

Das Repo ist öffentlich. Seit 6.12.2026 gilt (so für alle peBs-Repos festgelegt):

- Lizenz MIT (Datei `LICENSE`). Die README endet mit dem Abschnitt „Haftungsausschluss“ (privates Hobbyprojekt,
  kostenlos und ohne Gewähr, Nutzung auf eigene Gefahr, darunter eine englische Zeile) – beim Überarbeiten der
  README stehen lassen.
- Tests, Beispiele und Kommentare nur mit erfundenen Namen und Orten (z. B. „Musterstadt“): keine echten Namen,
  Adressen, Koordinaten, Kennzeichen, Vertrags- oder Versichertennummern, Zugangsdaten oder Messwerte.

## Fragezeichen und Zahnrad (ab 1.20.0, gemeinsamer Baustein `PebsLeiste`)

- Regel des Nutzers für alle peBs-Karten (30.12.2026, Muster: peBs FRITZ!Box-Infos 1.14.0): Erklärungen stehen nur hinter
  einem Fragezeichen, Einstellungen nur hinter einem Zahnrad – beide rechts außen in einer schmalen Zeile über der Karte.
  Nur die Zeichen öffnen (nicht die Zeile, kein Pfeil nach unten). Der Bereich geht direkt darunter auf: Erklärungen grün
  umrandet, Einstellungen blau (`#1976d2`), Kopf- und Fußzeile in der Rahmenfarbe mit Pfeil nach oben, beide schließen auf
  ganzer Breite. Abschnitte der Erklärungen als kräftige Balken: „Zu den Einstellungen“ (nur solange sie offen sind),
  „Zum Reiter …“ (nur der gerade offene Reiter – nicht überall dieselbe Hilfe), „Allgemein“.
- Baustein `PebsLeiste` (Block „Fragezeichen und Zahnrad (gleich in allen peBs-Karten)“, Vorlage: peBs-ha-update-ueberwachung (ab 1.3.0)) –
  unverändert übernehmen. Er hält Zeile und Bereiche in einem eigenen Knoten (`#pl`) und setzt ihn nach jedem Zeichnen an
  den Anfang des Schattenbaums: `PebsLeiste.zeichnen(this, { hilfe, einst, einstHilfe, geaendert, neu })` direkt nach
  dem Zeichnen, vor dem Anbinden der Klicks. Offen/zu: `PebsLeiste.offen(karte, name)`, `PebsLeiste.oeffnen(…)`.
- peBs Menü-Zahlen (ab 2.14.0): `pebsEinstellungenPlatz()` gibt `PebsLeiste.platz(this)` zurück – bei offenen
  Einstellungen `#pl-mz`, sonst `null`. Dort stehen die Schalter „Im Menü mitzählen“; Menü-Zahlen zeigt für die Karte kein
  eigenes Zahnrad mehr. Hat die Karte keine eigenen Einstellungen, zeigt sie das Zahnrad nur, wenn Menü-Zahlen nachfragt.
- In dieser Karte:
  - `karteHtml(m)` lässt mit `m.hilfeOben` die Erklärungen weg; `_render()` gibt `hilfeTabHtml(m)` und `hilfeAllgemeinHtml(m)` an `PebsLeiste`.
  - Die Einstellungen stehen seit 1.21.0 im blauen Bereich (siehe unten „Einstellungen im blauen Bereich“).
- Auf- und Zuklappen: gemeinsamer Baustein `PebsKlappen` (unverändert aus peBs News 1.10.0), eingebunden mit
  `PebsKlappen.anbinden(shadowRoot)` – Doppelpfeil rechts an jeder aufklappbaren Zeile, ganze Zeile antippbar, Zeile
  „Zuklappen“ am Ende; ausnehmen mit `data-pebs-klapp="aus"`. Keine eigene `summary::after`-Gestaltung in der Karte.
- Neue Erklärungen weiter mit `_hilfe(…)` im betroffenen Reiter schreiben – sie landen von selbst hinter dem Fragezeichen.
  Nicht wieder unten in den Reiter oder als eigenen Reiter „Hilfe“/„Einstellungen“ bauen.
- Geprüft am 30.12.2026 im Test-Browser (echtes Chrome mit nachgebautem Home Assistant: Fragezeichen, Reiterwechsel,
  Zuklappen, Platz für Menü-Zahlen übersteht das Neuzeichnen); im echten Home Assistant vom Nutzer noch nicht angesehen.

### Zeilenfarben, Version in der Kopfzeile (ab 1.20.1, Baustein `PebsLeiste` wie in peBs-ha-youtube 1.26.5)

- Aufklappbare Zeilen im grünen und blauen Bereich hinterlegt (`--pl-zeile` grau, `--pl-zeile-offen` hellgrün/hellblau, oben und „Zuklappen“ unten) und schmaler.
- Im blauen Bereich keine Trennlinien (`section`, `hr`) und kein Leerraum vor den Überschriften-Balken.
- Versionsnummer rechts in der Kopfzeile: Getter `pebsVersion` der Karte (oder `version` an `PebsLeiste.zeichnen`); eigene Versionszeilen in Erklärungen/Einstellungen entfernt.

### Einstellungen im blauen Bereich (ab 1.21.0)

- Wunsch des Nutzers (31.12.2026): Das Einstellungs-Fenster zieht in den blauen Bereich hinter dem Zahnrad über der Karte;
  das Zahnrad in der Kopfzeile der Karte ist weg. Fenster gibt es nur noch für Fahrt, Ladung und Tankung. Vorbild: peBs Familienaufgaben 1.25.0.
- `_plZeichnen(m)` ruft `PebsLeiste.zeichnen` mit `einst: () => einstellungenHtml(this._es, m)`, `einstHilfe` (`hilfeEinstHtml`),
  `geaendert`, `schonen: true` und `neu`. `einstellungenHtml` liefert `<div class="fb-einst">…` mit `<h4>` je Abschnitt und Fuß
  („Änderungen verwerfen“, „Speichern“); Knöpfe tragen dort `data-e` statt `data-a`, damit `_klick` der Karte sie nicht aufgreift.
- Entwurf `this._es` (`_esAnlegen`; Form wie früher `this._dlg` mit `art: "einstellungen"`): bleibt beim Zuklappen erhalten, solange
  etwas geändert ist (`_esGeaendert`, oranger Punkt über `_esMerk`); nach „Speichern“ oder „Änderungen verwerfen“ neu aus den Daten.
  Der Bereich bleibt nach dem Speichern offen. „Ort löschen“ und „Aus dem Verlauf nachtragen“ wirken sofort.
- Ereignisse an der Wurzel der Karte: `_esKlick`, `_esFeld`. Neu zeichnen über `_esZeichnen()` (wählt das Feld vorher ab, weil der
  Baustein mit `schonen` den Bereich stehen lässt, solange ein Feld ausgewählt ist); `_esBusy`, `_esFehler` statt `_beschaeftigt`, `_dlgFehler`.
- Stil: `EINST_CSS` wird beim Laden aus `DIALOG_CSS_ROH` erzeugt (jede Regel mit `.fb-einst ` davor, ohne die Regeln für das Fenster
  selbst) und steht im `<style>` der Karte. Rückmeldung beim Speichern: `_spKarte`.
- Geprüft am 31.12.2026 im Test-Browser (echtes Chrome, nachgebautes Home Assistant mit echten Daten): Eingabe mit Fehler, Tippen
  während neu gezeichnet wird, Zuklappen mit Entwurf, Speichern (auch Ladepreis je Ort), Nachtragen, Verwerfen, Fenster einer Fahrt;
  im echten Home Assistant vom Nutzer noch nicht angesehen.

## Felder im Karten-Editor (ab 1.22.0)

- Wunsch des Nutzers (1.1.2027): alles im gewohnten Editor von Home Assistant in Feldern ändern, nie nur im Code.
- Gemeinsamer Baustein `PebsFelder` (gleich in allen peBs-Karten): Karten geben `PebsFelder.form([...])` in `getConfigForm()`
  zurück, Zeilen einer Entitäten-Karte `PebsFelder.element([...])` in `getConfigElement()`. Jede neue Einstellung dort eintragen.
- Regeln: lange Listen ans Ende, Überschriften nach oben; keine Listen in Listen (flache Felder nehmen und in `setConfig`
  umrechnen); Schalter nur so, dass „aus“ der Standard ist (`ohne_…`), weil ein fehlender Wert als „aus“ erscheint; Auswahlwerte
  als Text. `PebsFelder.sauber(config)` vor dem Mischen mit Standardwerten, geleerte Felder kommen als `undefined`.

## Jede Frage bringt ihre Belege mit (ab 1.23.0)

- Regel des Nutzers vom 2.1.2027 für alle peBs-Integrationen: Was er entscheiden soll, muss er dort ansehen können, wo er
  entscheidet – Dokumente, Buchungen, Messwerte, Quellen. Kein „ansehen in der Karte“, kein bloßer Dateiname; und erst
  selbst nachsehen, dann fragen. Neue Fragen ohne Belege nicht ausliefern (Prüfung: `pebs_assistent.fragen_pruefen`).
- Tankzahlung ohne Eintrag: `tabelle` mit Buchungstext und den letzten drei Tankungen; Regel-Vorschlag: `details` mit den
  Zahlungen. Bewusst kein `details` an der Zahlung – sonst blendet der Assistent „Beleg suchen“ aus.

## Groß ansehen und drucken (ab 1.25.0, gemeinsame Ansicht im peBs Assistenten)

- Wunsch des Nutzers vom 2.1.2027: „Drucken“ und Zoomen mit zwei Fingern überall, wo ein Dokument, ein Foto „oder sonst
  irgendwas“ angezeigt oder geöffnet wird. Die Ansicht liegt einmal im peBs Assistenten (ab 1.122.0,
  `frontend/pebs-ansehen.js`; Abschnitt „Gemeinsame Ansicht“ in dessen CLAUDE.md, Angaben in dessen README).
- Hier nur das Merkmal `data-pebs-ansehen` (Helfer `pebsAnsehen`, `pebsAnsehenDa`, `pebsPaperless` – gleich in allen
  peBs-Karten): Den Tipp fängt der Assistent am `document` ab, die Karte sieht ihn nicht. Ohne Assistenten bleibt alles wie
  vorher. Stellen: Tankbeleg im Dialog (`belegBereich`: PDF und Knopf „Drucken“).
- Neue Stellen, die eine Datei zeigen oder öffnen, ebenso bauen – nicht mit `window.open` auf eine Datei. Ausdrückliche
  Knöpfe „In Paperless“ und „Öffnen“ bleiben.

## Tankungen an der Buchung in peBs Kontoauszüge (dort ab 1.61.0)

- peBs Kontoauszüge holt `liste` → `tankungen` (`id`, `datum`, `eur`, `liter`, `preis_l`, `km_stand`, `voll`, `beleg`,
  `geschaetzt`) und `assistent_offen` → Gruppe `tankzahlungen` (Kennung = Buchung), hört auf das Dispatcher-Signal
  `fahrtenbuch_aktualisiert` und öffnet Tankbelege über `/api/fahrtenbuch/beleg/<id>`. Ändert sich davon etwas oder die
  Zuordnungsregel in `konto.py` (5 Cent, 3 Tage, ab 10 €), dort `tanken.py` mitziehen.
