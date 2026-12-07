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
  Auswertung Tankbelege sind, aber nicht sicher lesbar.
- Öffentliches Repo: keine echten Beträge, Tankstellen, Konten oder Buchungstexte in Tests und Commits.

