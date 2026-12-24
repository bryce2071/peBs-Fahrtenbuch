# Hinweise für Claude

## Versionsnummern und Releases

- Jede Änderung an `custom_components/` bekommt eine neue Versionsnummer `x.y.z`: Fehlerbehebung → z, neue Funktion → y, große Umstellung → x.
- Die Nummer steht an diesen Stellen und muss überall gleich sein:
  - `custom_components/fahrtenbuch/manifest.json` („version“)
  - `custom_components/fahrtenbuch/const.py` (`VERSION`)
  - `custom_components/fahrtenbuch/frontend/fahrtenbuch-karte.js` (`FBK_VERSION`)
- Nach dem Push auf `main` legt die Action „Release“ (`.github/workflows/release.yml`) Tag und GitHub-Release mit dieser Nummer an (ohne „v“, z. B. `1.4.0`). Die Commit-Texte seit dem letzten Release werden zu den Release-Notes, die Home Assistant im Update-Dialog zeigt – deshalb als Betreff „x.y.z: Was ist neu“ und darunter kurz auf Deutsch, was sich ändert.
- Ohne neue Nummer gibt es kein Release, und der Marketplace in Home Assistant bietet kein Update an; die Action schlägt dann fehl. Tags und Releases nicht von Hand anlegen oder verschieben.
- In Home Assistant installieren: warten, bis GitHub das Release in der Liste zeigt (`gh api repos/bryce2071/peBs-Fahrtenbuch/releases --jq '.[0].tag_name'` ergibt `x.y.z`; das dauert manchmal einige Minuten, vorher sieht es der Marketplace nicht), dann im Marketplace `update_information` und `download` für dieses Repo, danach Home Assistant neu starten.

## Zusammenspiel mit peBs Assistent

- Entscheidungen für den Assistenten: `assistent.py` (Dienste `assistent_offen`, `assistent_entscheiden`) und
  `konto.py` (Abgleich der Tankzahlungen aus peBs Kontoauszüge, reine Logik). Ändern sich Felder oder Antworten, in
  peBs Assistent (Karte, „Zu entscheiden“) und dessen README mitziehen.
- Die Karte springt mit `window.pebsAssistent.oeffnen` in den Assistenten („+ Tanken“, „Beleg hochladen“, Hinweise im
  Tab Tanken); ohne den Assistenten bleibt alles in der eigenen Karte (Maske, Listen, ✕ zum Verwerfen).
- `tankbelege_suchen` mit `paperless_id` und `erzwingen` nutzt der Assistent für Belege, die laut Upload bzw.
  Auswertung Tankbelege sind, aber nicht sicher lesbar. Mit `paperless_id` allein fragt er ab peBs Assistent 1.57.2
  bestätigte Tankbelege ab, die nicht in den letzten 3 Tagen nach Paperless kamen (z. B. Altbestand), mit `probelauf`
  sieht er nur nach (1.57.1). Die Texte in `ergebnis[].aktion` liest dort `logik.fahrtenbuch_aktion` – neue oder
  geänderte Texte (ab 1.13.2 „älter als 60 Tage (TT.MM.JJJJ) – nicht als Tankung vorgeschlagen“) dort mitziehen.
- Öffentliches Repo: keine echten Beträge, Tankstellen, Konten oder Buchungstexte in Tests und Commits.

## Position halten (gemeinsamer Baustein)

- `PebsPosition` steht vor den übrigen gemeinsamen Bausteinen und ist in allen peBs-Karten gleich (zuletzt aus peBs
  Kostenaufstellung 1.6.0) – Änderungen in allen Karten mitziehen. Eingebunden mit `PebsPosition.anbinden(this.shadowRoot)`
  direkt nach `attachShadow`: Was angetippt wurde, bleibt beim Neuzeichnen an seiner Stelle (verschwindet es, rückt das
  Nächste nach); ohne Tippen bleibt stehen, was oben im Bild ist. Eigenes Rollen, Mausrad, Tasten und eine Größenänderung
  des Bildes (Handy-Tastatur) beenden den Halt.
- Von selbst rollt die Karte nur über `PebsPosition.zeigen(el)`: nur so weit, dass der Anfang zu sehen ist
  (`{ ganz: true }`: das ganze Element, wenn es passt) – kein `scrollIntoView` mit `block: "start"`/`"center"`, nie von
  selbst ganz nach oben. `{ oben: true }` nur für Sprünge aus einer anderen Karte (Link mit Parameter).
- `PebsPosition` ab 1.15.1: fängt `wurzel.innerHTML = …` ab und hält die Höhe der Karte, bis die neue `ha-card` ihren
  Inhalt zeigt (Lit zeichnet erst im nächsten Microtask – vorher rollte die Seite beim Tippen ganz nach oben); beim
  Tippen gelten zuerst Elemente mit `data-…`/`id`, dann erst Klassen. Gleich in allen peBs-Karten (seit 24.12.2026).

## peBs-Verbund (ab 1.15.0)

- Zentrale im peBs Assistenten (ab 1.69.0, Beschreibung dort in `docs/verbund.md`). `verbund.py` (ohne HA): Dienst
  `verbund_suchen` (nur Antwort) findet Tankungen zu `paperless:<Kennung>` (über den Tankbeleg der Tankung; Tankbelege
  noch ohne Tankung als `tankbeleg`) und zu `buchung:<Kennung>` (Abbuchung aus peBs Kontoauszüge, dieselbe Regel wie
  `konto.zuordnen` – `konto.tankungen_zu_buchungen`; nur mit den zuletzt geholten Tankzahlungen `Entscheidungen._bank`,
  es wird nichts neu geholt). Keine eigenen Einträge im Verbund (kein `verbund_eintraege`).
- „Zu entscheiden“ (`assistent.py`): Einträge tragen `bezuege` (Tankbeleg: `paperless:`, dazu `buchung:` der passenden
  Abbuchung; Tankzahlung: `buchung:`) – der peBs Assistent (ab 1.73.0) zeigt darunter „Dazu in anderen
  Integrationen“. Erklärt in „Wichtig zu wissen“ der Karte. Test: `tests/test_verbund.py`.
