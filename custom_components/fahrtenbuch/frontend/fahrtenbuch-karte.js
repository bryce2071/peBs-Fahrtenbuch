/*
 * Fahrtenbuch-Karte – Lovelace-Karte für das Fahrtenbuch mit Verbrauchsermittlung (Integration „Fahrtenbuch“).
 *
 * - Kacheln: E-Auto kWh/100 km (ab Steckdose) und €/100 km, Verbrenner l/100 km und €/100 km
 * - Fahrten (E-Auto): nach Tagen, Start → Ziel, km, Akku vorher/nachher, kWh/100 km, Kosten;
 *   antippen = Details, Start/Ziel benennen (auch für alle Fahrten an diesem Ort), Fahrer, Notiz, löschen
 * - Laden (E-Auto): Ort, Akku vorher → nachher, kWh (Wallbox gemessen oder geschätzt), Sonnenanteil, Kosten,
 *   Verbrauch seit der letzten Ladung; kWh und Preis eintragen, Preis für den Ort merken
 * - Tanken (Verbrenner): „+ Tanken“ mit Datum, km-Stand, Litern, €/l (Vorschlag: aktueller Benzinpreis) und Betrag;
 *   Verbrauch nach der Volltank-Methode. Beleg: Foto aufnehmen oder Bild/PDF wählen – mit Paperless-ngx wird er dort
 *   abgelegt und Liter, €/l, Betrag (bei neuen Tankungen auch Datum und Tankstelle) in die Maske übernommen.
 *   Neue Belege in Paperless (z. B. E-Belege der Tankstellen-App) und hochgeladene Belege ohne gespeicherte Tankung
 *   stehen als Vorschläge über der Liste: antippen = Maske mit allen Werten, nur der km-Stand fehlt
 *   Mit peBs Assistent (window.pebsAssistent): „+ Tanken“ und „Beleg hochladen“ springen in dessen Upload, neue
 *   Tankbelege und Tankzahlungen laut Konto stehen hier nur als Hinweis – entschieden wird im Assistenten
 *   (Dienste fahrtenbuch.assistent_offen / assistent_entscheiden); „ohne Beleg“ öffnet die Maske direkt
 * - Übersicht: Monat und gesamt, Vergleich E-Auto ↔ Verbrenner (ohne Tankungen mit dem angenommenen Verbrauch)
 * - Summen: geladene kWh und bezahlte € je Tag (Monat oben), Monat (dessen Jahr) oder Jahr – nach Ort
 *   (kostenloser Ladeort, Zuhause, Auswärts) oder nach Kosten (kostenlos, kostengünstig, teuer); Diagramm und Tabelle
 * - Daten über den Dienst fahrtenbuch.liste (ältere Pyscript-Fassung: pyscript.fahrtenbuch_liste); lädt neu, wenn
 *   sich sensor.fahrtenbuch (Attribut version) ändert. Die Namen der Autos und des kostenlosen Ladeorts kommen aus
 *   der Einrichtung der Integration.
 *
 * Konfiguration (alles optional außer type):
 *   type: custom:fahrtenbuch-karte
 *   titel: ""
 *   tab: fahrten | laden | tanken | uebersicht | summen
 *   personen: [Anna, Ben]          # Fahrer zum Antippen
 */
const FBK_VERSION = "1.25.1";
const FBK_HERKUNFT = "peBs Fahrtenbuch";
const BELEG_URL = "/api/fahrtenbuch/beleg";
const WT = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"];
const WT_LANG = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"];
const MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
const TABS = [
  ["fahrten", "Fahrten"],
  ["laden", "Laden"],
  ["tanken", "Tanken"],
  ["uebersicht", "Übersicht"],
  ["summen", "Summen"],
];
const NB = " "; // geschütztes Leerzeichen (U+00A0) zwischen Zahl und Einheit
const KWH100 = `kWh/100${NB}km`;
const STANDARD = {
  titel: "",
  tab: "fahrten",
  personen: [],
  sensor: "sensor.fahrtenbuch",
  astra_annahme: "", // nur für die ältere Pyscript-Fassung: Helfer mit dem angenommenen Verbrauch des Verbrenners
};
// Herkunft der geladenen Energie – feste Reihenfolge = Reihenfolge im Balken und in der Legende
export const ENERGIE = [
  ["sonne_kwh", "Sonne", "s1"],
  ["netz_kwh", "Netz zuhause", "s2"],
  ["firma_kwh", "kostenlos", "s3"],
  ["unterwegs_kwh", "unterwegs", "s4"],
];
// Anzeigenamen aus der Einrichtung der Integration (Antwort von fahrtenbuch.liste: namen)
export const NAMEN = { e: "E-Auto", v: "Verbrenner", firma: "" };

// ---------- reine Hilfsfunktionen (ohne DOM, in Node testbar) ----------

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
/* Groß ansehen, zoomen und drucken in der gemeinsamen Ansicht des peBs Assistenten (ab dessen 1.122.0; gleich in allen
   peBs-Karten): Merkmal für einen Link, Knopf oder ein Bild, den Tipp fängt der Assistent ab. Ohne ihn bleibt ein Link ein
   gewöhnlicher Link; Knöpfe nur zeigen, wenn pebsAnsehenDa(). */
const pebsAnsehen = (o) => ` data-pebs-ansehen="${esc(JSON.stringify(o))}"`;
const pebsAnsehenDa = () => typeof window.pebsAssistent?.ansehen === "function";

export function istZahl(x) {
  return x !== null && x !== undefined && x !== "" && typeof x !== "boolean" && Number.isFinite(Number(x));
}

// Zahl im deutschen Format (1.234,5); „–“, wenn es keine Zahl ist
export function zahl(x, st = 1) {
  if (!istZahl(x)) return "–";
  const n = Number(x);
  const f = Math.abs(n).toFixed(st);
  const [g, k] = f.split(".");
  const neg = n < 0 && Number(f) !== 0;
  return (neg ? "−" : "") + g.replace(/\B(?=(\d{3})+(?!\d))/g, ".") + (k ? "," + k : "");
}

export function km(x) {
  return istZahl(x) ? zahl(x, 0) + NB + "km" : "–";
}

export function eur(x) {
  return istZahl(x) ? zahl(x, 2) + NB + "€" : "–";
}

// Prozent ohne Leerzeichen: „39%“
export function pct(x) {
  return istZahl(x) ? zahl(Math.round(Number(x)), 0) + "%" : "–";
}

export function pct1(x) {
  return istZahl(x) ? zahl(x, 1) + "%" : "–";
}

// Wert für ein Eingabefeld: 0.38 → "0,38", leer ohne Wert
export function feldWert(x) {
  return istZahl(x) ? String(Number(x)).replace(".", ",") : "";
}

export function pad(n) {
  return String(n).padStart(2, "0");
}

// Uhrzeit aus ISO-Zeit mit Ortszeit-Versatz („2026-11-20T07:42:50+01:00“ → „07:42“)
export function hm(iso) {
  const s = String(iso || "");
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(s) ? s.slice(11, 16) : "";
}

export function tagVon(iso) {
  return String(iso || "").slice(0, 10);
}

export function dParse(s) {
  const [y, m, d] = String(s).split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

export function dStr(dt) {
  return `${dt.getUTCFullYear()}-${pad(dt.getUTCMonth() + 1)}-${pad(dt.getUTCDate())}`;
}

export function dAdd(s, n) {
  const dt = dParse(s);
  dt.setUTCDate(dt.getUTCDate() + n);
  return dStr(dt);
}

export function dWt(s) {
  return (dParse(s).getUTCDay() + 6) % 7; // 0 = Montag
}

export function datumKurz(s) {
  return `${WT[dWt(s)]} ${s.slice(8, 10)}.${s.slice(5, 7)}.`;
}

export function datumLang(s) {
  return `${WT_LANG[dWt(s)]}, ${s.slice(8, 10)}.${s.slice(5, 7)}.${s.slice(0, 4)}`;
}

export function monatText(m) {
  const [y, mo] = String(m || "").split("-").map(Number);
  return y && mo >= 1 && mo <= 12 ? `${MONATE[mo - 1]} ${y}` : "";
}

export function tagTitel(d, heute) {
  const kurz = `${WT_LANG[dWt(d)]}, ${d.slice(8, 10)}.${d.slice(5, 7)}.`;
  if (d === heute) return "Heute · " + kurz;
  if (heute && d === dAdd(heute, -1)) return "Gestern · " + kurz;
  return kurz;
}

export function minutenZwischen(a, b) {
  const x = Date.parse(a);
  const y = Date.parse(b);
  return Number.isFinite(x) && Number.isFinite(y) ? Math.round((y - x) / 60000) : null;
}

export function dauerText(min) {
  if (min === null || min === undefined || !(min >= 0)) return "";
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  const r = min % 60;
  return r ? `${h} h ${r} min` : `${h} h`;
}

// heutiges Datum in der Zeitzone von Home Assistant
export function heuteIn(tz, date = new Date()) {
  try {
    const p = {};
    for (const x of new Intl.DateTimeFormat("en-CA", { timeZone: tz || undefined, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(date)) p[x.type] = x.value;
    return `${p.year}-${p.month}-${p.day}`;
  } catch (e) {
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  }
}

// Zahl aus einem Eingabefeld: „1,5“, „1.5“, „1.234,50“ – null = leer, NaN = keine Zahl
export function zahlLesen(s) {
  let t = String(s ?? "").trim().replace(/\s/g, "").replace(/(€|ct|kwh|km|l)$/i, "");
  if (t === "") return null;
  if (t.includes(",")) t = t.replace(/\./g, "").replace(",", ".");
  if (!/^-?\d*\.?\d+$/.test(t)) return NaN;
  return Number(t);
}

// km-Stand aus einem Eingabefeld: „123.456“ = 123456
export function kmLesen(s) {
  const t = String(s ?? "").trim().replace(/[\s.']/g, "").replace(/km$/i, "");
  if (t === "") return null;
  return /^\d+$/.test(t) ? parseInt(t, 10) : NaN;
}

export function gruppieren(liste, fn) {
  const aus = [];
  for (const x of liste) {
    const k = fn(x);
    if (!aus.length || aus[aus.length - 1].k !== k) aus.push({ k, eintraege: [] });
    aus[aus.length - 1].eintraege.push(x);
  }
  return aus;
}

function summeVon(liste, feld) {
  return liste.reduce((s, x) => s + (istZahl(x[feld]) ? Number(x[feld]) : 0), 0);
}

// Verbrenner mit angenommenem Verbrauch (l/100 km × aktueller Benzinpreis)
export function astraAnnahme(daten, annahme) {
  const preis = Number(((daten && daten.einstellungen) || {}).benzinpreis);
  const a = Number(annahme);
  if (a > 0 && preis > 0) return { l100: a, eur100: a * preis, art: "annahme" };
  return { l100: null, eur100: null, art: "" };
}

// Verbrenner-Werte für die Kachel: Monat, sonst gesamt, sonst Annahme
export function astraWerte(daten, annahme) {
  const m = ((daten && daten.summe_monat) || {}).astra || {};
  const g = ((daten && daten.summe_gesamt) || {}).astra || {};
  if (istZahl(m.l100)) return { l100: Number(m.l100), eur100: istZahl(m.eur100) ? Number(m.eur100) : null, art: "monat" };
  if (istZahl(g.l100)) return { l100: Number(g.l100), eur100: istZahl(g.eur100) ? Number(g.eur100) : null, art: "gesamt" };
  return astraAnnahme(daten, annahme);
}

// Verbrenner-Wert für den Vergleich: gemessen (gesamt), sonst Annahme
export function astraVergleich(daten, annahme) {
  const g = ((daten && daten.summe_gesamt) || {}).astra || {};
  if (istZahl(g.eur100)) return { l100: istZahl(g.l100) ? Number(g.l100) : null, eur100: Number(g.eur100), art: "gemessen" };
  return astraAnnahme(daten, annahme);
}

// Was hätten die Kilometer des E-Autos mit dem Verbrenner gekostet?
export function vergleich(mg, astra) {
  if (!mg || !(Number(mg.km) > 0) || !astra || !istZahl(astra.eur100)) return null;
  const kmMg = Number(mg.km);
  const mgEur = istZahl(mg.eur_100) ? (kmMg * Number(mg.eur_100)) / 100 : istZahl(mg.fahrkosten) ? Number(mg.fahrkosten) : null;
  if (mgEur === null) return null;
  const astraEur = (kmMg * Number(astra.eur100)) / 100;
  return { km: kmMg, mgEur, astraEur, diff: astraEur - mgEur };
}

export function vergleichText(v, astra) {
  if (!v) return "";
  const basis = astra && astra.art === "annahme" ? ` (angenommen ${zahl(astra.l100, 1)}${NB}l/100${NB}km zum aktuellen Benzinpreis)` : "";
  const t = `Mit dem ${NAMEN.v} hätten die ${km(v.km)} etwa ${eur(v.astraEur)} gekostet${basis}, mit dem ${NAMEN.e} ${eur(v.mgEur)}`;
  if (v.diff >= 0.5) return `${t} – rund ${eur(v.diff)} gespart.`;
  if (v.diff <= -0.5) return `${t} – der ${NAMEN.v} wäre ${eur(-v.diff)} günstiger gewesen.`;
  return `${t} – etwa gleich teuer.`;
}

export function energieTeile(mg) {
  const teile = ENERGIE.map(([k, name, cls]) => ({ name, cls, kwh: istZahl(mg && mg[k]) ? Math.max(0, Number(mg[k])) : 0 }));
  const summe = teile.reduce((s, t) => s + t.kwh, 0);
  return { summe, teile: teile.map((t) => ({ ...t, anteil: summe > 0 ? t.kwh / summe : 0 })) };
}

// Daten für fahrtenbuch.tanken aus dem Formular
export function tankDaten(f) {
  const kmw = kmLesen(f.km);
  const l = zahlLesen(f.liter);
  const p = zahlLesen(f.preis);
  const b = zahlLesen(f.betrag);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(f.datum || ""))) return { fehler: "Bitte ein Datum wählen." };
  if (!(kmw > 0)) return { fehler: "Bitte den km-Stand angeben (nur Ziffern)." };
  if (!(l > 0)) return { fehler: "Bitte die getankten Liter angeben." };
  if (Number.isNaN(p) || (p !== null && p < 0)) return { fehler: "Der Preis je Liter ist keine Zahl." };
  if (Number.isNaN(b) || (b !== null && b < 0)) return { fehler: "Der Betrag ist keine Zahl." };
  const daten = { datum: f.datum, km: kmw, liter: l, voll: !!f.voll, notiz: String(f.notiz || "").trim() };
  if (f.betragGetippt && b > 0) {
    daten.betrag = b;
    if (f.preisGetippt && p > 0) daten.preis_l = p;
  } else if (p > 0) {
    daten.preis_l = p;
  }
  // Beleg nur, wenn er sich geändert hat ("" = abnehmen)
  if ((f.beleg || "") !== (f.belegAlt || "")) daten.beleg = f.beleg || "";
  if (f.id) daten.id = f.id;
  return { daten };
}

// ---------- Tankbeleg ----------

// Werte vom Beleg in Worten: „16,81 l · 1,969 €/l · 33,10 €“
export function belegWerteText(w) {
  if (!w) return "";
  const teile = [];
  if (istZahl(w.liter)) teile.push(`${zahl(w.liter, 2)}${NB}l`);
  if (istZahl(w.preis_l)) teile.push(`${zahl(w.preis_l, 3)}${NB}€/l`);
  if (istZahl(w.betrag)) teile.push(eur(w.betrag) + (istZahl(w.rabatt) && Number(w.rabatt) > 0 ? ` (nach ${eur(w.rabatt)} Rabatt)` : ""));
  return teile.join(" · ");
}

// Weichen die Werte vom Beleg von der Maske ab?
export function belegWeichtAb(f, w) {
  if (!w) return false;
  const paare = [["liter", "liter", 0.005], ["preis_l", "preis", 0.0005], ["betrag", "betrag", 0.005]];
  return paare.some(([wk, fk, tol]) => {
    if (!istZahl(w[wk])) return false;
    const x = zahlLesen(f[fk]);
    return !(x !== null && Math.abs(x - Number(w[wk])) <= tol);
  });
}

// Werte vom Beleg in die Maske. Ohne „alles“ nur in leere Felder (bei neuen Tankungen auch in den vorgeschlagenen
// Preis, das Datum – höchstens 14 Tage daneben – und die leere Notiz); „alles“ = Knopf „Werte übernehmen“.
// Gibt die geänderten Felder zurück.
export function belegWerteEintragen(f, w, alles = false, neu = true) {
  const geaendert = [];
  if (!w) return geaendert;
  const leer = (k) => !String(f[k] ?? "").trim();
  const setze = (k, v) => {
    if (f[k] !== v) {
      f[k] = v;
      geaendert.push(k);
    }
  };
  if (istZahl(w.liter) && (alles || leer("liter"))) setze("liter", feldWert(w.liter));
  if (istZahl(w.preis_l) && (alles || leer("preis") || (neu && !f.preisGetippt))) {
    setze("preis", feldWert(w.preis_l));
    f.preisGetippt = true;
  }
  if (istZahl(w.betrag) && (alles || leer("betrag"))) {
    setze("betrag", feldWert(w.betrag));
    f.betragGetippt = true;
  }
  const dt = String(w.datum || "");
  if (neu && !f.datumGetippt && /^\d{4}-\d{2}-\d{2}$/.test(dt) && /^\d{4}-\d{2}-\d{2}$/.test(String(f.datum || ""))) {
    if (Math.abs(dParse(dt) - dParse(f.datum)) <= 14 * 86400000) setze("datum", dt);
  }
  if (w.tankstelle && leer("notiz")) setze("notiz", String(w.tankstelle));
  return geaendert;
}

export function belegStatusText(b, neu, eingetragen) {
  if (!b) return "";
  const w = b.werte || {};
  const werte = belegWerteText(w);
  if (b.status === "laden") return "Beleg wird geladen …";
  if (b.status === "senden") return "Geht an Paperless …";
  if (b.status === "lesen") return `Paperless liest den Beleg …${neu ? " Du kannst schon speichern." : ""}`;
  if (b.status === "fertig") {
    if (!werte) return "In Paperless abgelegt – Liter und Preis waren nicht lesbar, bitte selbst eintragen.";
    return `Vom Beleg${w.sicher ? "" : " (unsicher)"}: ${werte}${eingetragen ? " – eingetragen, bitte prüfen." : ""}`;
  }
  if (b.status === "fehler") return `${b.fehler || "Paperless hat den Beleg nicht gelesen."} Der Beleg bleibt trotzdem an der Tankung.`;
  return neu ? "Wird mit der Tankung gespeichert." : "An der Tankung gespeichert.";
}

function dateiKnopf(name, text, ic, aus) {
  const kamera = name === "kamera";
  return `<label class="btn klein datei${aus ? " aus" : ""}">${icon(ic)}<span>${esc(text)}</span><input type="file" data-datei="${name}" accept="${kamera ? "image/*" : "image/*,application/pdf"}"${kamera ? ' capture="environment"' : ""}${aus ? " disabled" : ""}></label>`;
}

// Inhalt des Bereichs „Beleg“ in der Tanken-Maske (wird beim Hochladen und Lesen allein neu gezeichnet)
export function belegInnenHtml(d, m) {
  const b = d.beleg;
  const pl = !!(m && m.daten && m.daten.tankbelege && m.daten.tankbelege.paperless);
  const fehler = d.belegFehler ? `<div class="fehler">${esc(d.belegFehler)}</div>` : "";
  if (d.belegLaedt) return `<div class="beleg-text">${icon("mdi:loading", "dreht")}<span>Beleg wird hochgeladen …</span></div>`;
  const assistent = !!(m && m.assistent);
  if (!b && assistent) {
    const text = d.e
      ? "Über den peBs Assistent: Paperless liest den Beleg, dann hängt das Fahrtenbuch ihn an diese Tankung (gleiche Liter, ±1 Tag). Die Maske schließt sich dabei – Änderungen vorher speichern."
      : "Mit Beleg geht es schneller über den peBs Assistent: Er liest Liter und Preis selbst, eingetragen wird dort. Die Maske schließt sich dabei.";
    return `<div class="beleg-knoepfe">${knopf("beleg-assistent", "Beleg hochladen", "klein", d, "mdi:file-upload-outline")}</div><small class="beleg-erkl">${esc(text)}</small>${fehler}`;
  }
  if (!b) {
    return `<div class="beleg-knoepfe">${dateiKnopf("kamera", "Foto vom Beleg", "mdi:camera", d.busy)}${dateiKnopf("datei", "Bild oder PDF", "mdi:paperclip", d.busy)}</div>
<small class="beleg-erkl">${esc(pl ? "Der Beleg wird in Paperless abgelegt; Liter, Preis und Betrag kommen dann vom Beleg." : "Der Beleg wird an der Tankung gespeichert.")}</small>${fehler}`;
  }
  const neu = !d.e;
  let bild;
  if (b.typ === "application/pdf") {
    bild = b.link
      ? `<a class="beleg-bild pdf" href="${esc(b.link)}" target="_blank" rel="noopener"${pebsAnsehen({ pfad: `${BELEG_URL}/${encodeURIComponent(b.id)}`, titel: "Tankbeleg" })}>${icon("mdi:file-pdf-box")}<span>PDF</span></a>`
      : `<div class="beleg-bild pdf">${icon("mdi:file-pdf-box")}<span>PDF</span></div>`;
  } else if (b.vorschau) {
    bild = `<img class="beleg-bild" src="${esc(b.vorschau)}" data-a="beleg-gross" alt="Tankbeleg" title="${d.belegGross ? "kleiner" : "größer"}">`;
    if (d.belegGross) bild = `<div class="pebs-zb">${bild}</div>`; // groß: mit zwei Fingern weiter zoomen
  } else {
    bild = `<div class="beleg-bild">${icon(b.status === "laden" ? "mdi:loading" : "mdi:receipt-text-outline", b.status === "laden" ? "dreht" : "")}</div>`;
  }
  const arbeitet = ["laden", "senden", "lesen"].includes(b.status);
  const text = `${arbeitet ? icon("mdi:loading", "dreht") : ""}<span>${esc(belegStatusText(b, neu, d.belegEingetragen))}</span>`;
  let h = `<div class="beleg-zeile${d.belegGross ? " gross" : ""}">${bild}<div class="beleg-text">${text}</div></div><div class="beleg-knoepfe">`;
  if (b.status === "fertig" && belegWeichtAb(d.f, b.werte)) h += knopf("beleg-uebernehmen", "Werte übernehmen", "haupt klein", d, "mdi:arrow-down-bold-box-outline");
  h += (assistent ? "" : dateiKnopf("datei", "Ersetzen", "mdi:swap-horizontal", d.busy)) + knopf("beleg-weg", "Entfernen", "rot klein", d, "mdi:close");
  // ab 1.25: groß ansehen und drucken in der gemeinsamen Ansicht des peBs Assistenten
  if ((b.vorschau || b.link) && pebsAnsehenDa()) h += `<button type="button" class="btn klein"${pebsAnsehen({ titel: "Tankbeleg", drucken: true, ...(b.vorschau ? { bild: b.vorschau } : { pfad: `${BELEG_URL}/${encodeURIComponent(b.id)}` }) })}>${icon("mdi:printer-outline")}Drucken</button>`;
  if (b.paperless_link) h += `<a class="btn klein" href="${esc(b.paperless_link)}" target="_blank" rel="noopener">${icon("mdi:open-in-new")}Paperless</a>`;
  return h + `</div>${fehler}`;
}

export function tankHinweis(f) {
  const l = zahlLesen(f.liter);
  const p = zahlLesen(f.preis);
  const b = zahlLesen(f.betrag);
  if (f.betragGetippt && b > 0 && l > 0) return `= ${zahl(b / l, 3)}${NB}€/l`;
  if (l > 0 && p > 0) return `= ${eur(l * p)}`;
  return "";
}

function icon(name, cls) {
  return `<ha-icon icon="${name}"${cls ? ` class="${cls}"` : ""}></ha-icon>`;
}

// Zugeklappte Erklärung; ob offen oder zu, merkt sich die Karte in m.hilfeOffen. Leere Punkte (false, "") fallen weg.
export function hilfeEinstHtml(m) {
  return hilfeHtml(m, "einst", "Einstellungen ändern und speichern", [
    "Die Einstellungen des Fahrtenbuchs stehen seit 1.21 hier im blauen Bereich hinter dem Zahnrad über der Karte. Das Zahnrad in der Kopfzeile der Karte und das Fenster „Einstellungen“ gibt es nicht mehr.",
    "Sonnenstrom, Adressen und Ladepreise gelten erst mit <b>Speichern</b> ganz unten. Bis dahin zeigt das Zahnrad einen orangen Punkt, und der Entwurf bleibt erhalten, auch wenn du den Bereich zuklappst. „Änderungen verwerfen“ holt den gespeicherten Stand zurück.",
    "Sofort wirken „Löschen“ bei den benannten Orten (mit Nachfrage) und „Aus dem Verlauf nachtragen“.",
    "Darunter stehen die Schalter „Im Menü mitzählen“. Sie gehören zu „peBs Menü-Zahlen“ und wirken sofort, ohne Speichern.",
  ]);
}

export function hilfeHtml(m, key, titel, punkte, nachsatz = "") {
  const offen = m.hilfeOffen && m.hilfeOffen.has(key);
  return `<details class="pebs-hilfe" data-hilfe="${key}"${offen ? " open" : ""}><summary>${icon("mdi:help-circle-outline")}<span>${titel}</span>${icon("mdi:chevron-down", "pebs-hilfe-pfeil")}</summary><div class="pebs-hilfe-text"><ul>${punkte.filter(Boolean).map((p) => `<li>${p}</li>`).join("")}</ul>${nachsatz ? `<p>${nachsatz}</p>` : ""}</div></details>`;
}

export function hilfeAllgemeinHtml(m) {
  const e = esc(NAMEN.e);
  const v = esc(NAMEN.v);
  const firma = NAMEN.firma ? esc(NAMEN.firma) : "";
  return hilfeHtml(m, "allgemein", "Wichtig zu wissen", [
    "<b>Mit zwei Fingern zoomen (neu in 1.24):</b> Das Foto eines Tankbelegs (antippen macht es groß) lässt sich mit zwei Fingern größer und kleiner ziehen; die Stelle zwischen den Fingern bleibt stehen, mit einem Finger schiebst du den Ausschnitt. Am Rechner: Strg + Mausrad. Gezoomt wird nur die Datei in ihrem Rahmen, nicht die ganze Seite. Ein PDF öffnet sich im eigenen Fenster, dort zoomt die App bzw. der Browser selbst.",
    "<b>Groß ansehen und drucken (neu in 1.25):</b> Am Tankbeleg (Foto oder PDF) steht jetzt „Drucken“. Ein PDF öffnet beim Antippen gleich hier groß statt in einem neuen Fenster. Dort gibt es Plus und Minus, zwei Finger zum Zoomen und „Drucken“: Das schickt es direkt an den Drucker zu Hause (Schwarzweiß voreingestellt; Farbe, Seiten und Exemplare wählst du vorher), gespeichert wird nichts. Das Kreuz oder die Zurück-Taste schließt die Ansicht, du bist wieder an derselben Stelle. Braucht den peBs Assistenten (ab 1.122).",
    "<b>Einstellungen in Feldern (neu in 1.22):</b> Fahrer, Überschrift und Start-Reiter änderst du so: Dashboard bearbeiten (Stift oben rechts), dann bei der Karte „Bearbeiten“. Alles steht dort in Feldern, ohne Code.",
    "<b>Fragezeichen und Zahnrad (neu in 1.20):</b> Alle Erklärungen stehen jetzt hinter dem <b>Fragezeichen</b> rechts über der Karte – immer nur die zu dem, was gerade offen ist, und darunter „Allgemein“. Das <b>Zahnrad</b> daneben öffnet die Einstellungen; seit 1.21 alle Einstellungen des Fahrtenbuchs und darunter die Schalter „Im Menü mitzählen“ – das Zahnrad in der Kopfzeile der Karte und das Fenster „Einstellungen“ gibt es nicht mehr. Nur die beiden Zeichen öffnen. Der Bereich geht direkt darunter auf (Erklärungen grün, Einstellungen blau umrandet) und lässt sich oben und unten über die Zeile mit dem Pfeil schließen.",
    "<b>Auf- und Zuklappen (neu in 1.20):</b> Jede aufklappbare Zeile zeigt rechts einen Doppelpfeil und reagiert auf ganzer Breite. Ist sie offen, steht an ihrem Ende die Zeile „Zuklappen“; ein Tipp auf die offene Überschrift schließt sie ebenfalls. Neu in 1.20.1: Aufklappbare Zeilen sind hinterlegt (zugeklappt grau, offen hellgrün bzw. in den Einstellungen hellblau) und schmaler, in den Einstellungen gibt es keine Trennlinien und Leerräume mehr vor den Überschriften, und die Versionsnummer steht rechts in der Kopfzeile neben dem Pfeil.",
    "<b>Fragen an Claude als orange Zahl</b> (neu in 1.18): Hast du über „Claude fragen“ etwas gefragt, steht eine orange Zahl mit Sprechblase am Knopf „Claude fragen“ und am Reiter, an dem du gefragt hast – genauso links im Menü und oben am Tab. Sie zählt vom Absenden, bis du die Antwort gesehen hast. Grau ist sie, wenn „Fragen an Claude“ im Balken über der Karte nicht mitzählt.",
    "<b>Dubletten bei Tankbelegen</b> (neu in 1.17): Kommt ein Beleg zu einer Tankung, die schon einen hat, oder derselbe Beleg noch einmal, sortiert ihn das Fahrtenbuch von selbst aus (in Paperless bleibt er). Im peBs Assistenten steht dann oben unter „Zu tun“ nur eine Meldung mit „Zurückholen“. Passt ein Beleg nur zum Teil zu einer eingetragenen Tankung – gleicher Betrag, aber andere oder unlesbare Liter –, fragt der Assistent „Ist das doppelt?“ und zeigt beide direkt darunter.",
    "<b>Im peBs Assistenten korrigieren</b> (neu in 1.16): Dort steht unter jedem Dokument „Verarbeitet und weitergeleitet an“. „War kein Tankbeleg“ nimmt einen Vorschlag zurück bzw. den Beleg von der Tankung (die Tankung bleibt). Rückgängig geht an derselben Stelle.",
    `Fahrten und Ladungen beim ${e} erkennt Home Assistant selbst – aus der Fahrzeug-Integration, der Wallbox und evcc. Eine Fahrt ist alles zwischen zwei Mal „geparkt“, bei dem der km-Stand gestiegen ist. Tankungen beim ${v} trägst du selbst ein.`,
    `Die Kacheln oben vergleichen beide Autos je 100 km im gewählten Monat (mit ‹ › wechseln); antippen springt in den passenden Tab. „≈“ heißt geschätzt bzw. angenommen.`,
    `Strom kostet zuhause deinen Strompreis, Sonnenstrom den eigenen Wert aus den Einstellungen (Standard 8 ct, die entgangene Einspeisevergütung)${firma ? `, bei „${firma}“ nichts` : ""}; unterwegs zählt der gemerkte oder eingetragene Preis. Eine Fahrt kostet so viel, wie der Strom im Akku im Schnitt gekostet hat.`,
    `Beim ${v} rechnet das Fahrtenbuch nach der Volltank-Methode. Bis zwei Volltankungen da sind, nimmt der Vergleich einen angenommenen Verbrauch.`,
    `<b>Fehlender Tankbeleg</b> (neu in 1.19): Passen beim ${v} die Liter nicht zu den gefahrenen Kilometern, fragt das Fahrtenbuch nach und lässt den Zeitraum so lange aus dem Schnitt. Mehr dazu im Tab „Tanken“ unter „So funktioniert\'s“.`,
    `Fehlt etwas, etwa nach einem Ausfall: Einstellungen → „Aus dem Verlauf nachtragen“ sucht in den letzten 10 Tagen nach fehlenden Fahrten und Ladungen.`,
    `Alles liegt nur in deinem Home Assistant (mit täglicher Sicherung für 14 Tage). Adressen über OpenStreetMap gibt es nur, wenn du sie in den Einstellungen einschaltest.`,
    `<b>Speichern:</b> Der Knopf in der Maske blinkt „Wird gespeichert …“. Danach schließt sich die Maske und die Karte meldet, was gespeichert ist – klappt es nicht, bleibt sie offen, der Knopf zeigt rot „✗ Nicht gespeichert“ und der Grund steht in der Maske.`,
    `<b>Markieren und kopieren:</b> Texte und Zahlen lange antippen (Handy, Tablet) oder mit der Maus ziehen bzw. doppelt klicken – dann wie gewohnt kopieren. Solange etwas markiert ist, aktualisiert sich die Karte nicht, damit die Markierung bleibt; danach holt sie es nach. In Diagrammen zeigt ein Tipp auf einen Balken, Punkt oder ein Stück die Werte in einem Zettel: Er bleibt stehen, bis du daneben tippst, lässt sich markieren und hat „Kopieren“ für alles.`,
    `<b>Weitergeben und fragen:</b> Unter dem Vergleich ${e} ↔ ${v} (Monat und gesamt), „Woher kam der Strom?“, „Nach Monaten“ und den Summen stehen <b>Kopieren</b>, <b>Teilen</b>, <b>Als Aufgabe</b> und <b>Claude fragen</b>. Kopiert und geteilt wird, was dort zu sehen ist; Teilen schickt es an eine App (in der Android-App von Home Assistant „Teilen mit …“, dort „Nur einmal“ wählen), Als Aufgabe öffnet das Formular von peBs Familienaufgaben vorausgefüllt (Tag #Auto), Claude fragen schickt die Frage samt Text an den peBs Assistenten – die Antwort steht darunter. Unter der letzten Antwort von Claude steht <b>Antworten</b> (neu in 1.14): Das Feld öffnet sich genau dort, und Claude sieht beim Antworten seine Antwort davor.`,
    `<b>✕ zum Leeren:</b> Steht in einem Such- oder Eingabefeld etwas, zeigt es rechts ein ✕ – in Suchfeldern immer, in den anderen Feldern, während du darin schreibst (am Rechner auch beim Darüberfahren). Ein Tipp darauf leert das Feld; ein Suchfeld leert sich, ohne dass die Tastatur aufgeht. Strg+Z holt den Text gleich danach zurück. Datum und Uhrzeit haben kein ✕.`,
    `<b>An der Buchung in peBs Kontoauszüge (neu dort in 1.61):</b> Jede Tankung steht auch an ihrer Abbuchung (gleicher Betrag, höchstens 3 Tage daneben) – mit Liter, Preis, km-Stand und Tankbeleg. Eine Tankzahlung, die hier noch fehlt, trägt dort die Marke „Tankbeleg fehlt“; aufgeklappt geht es zum Hochladen oder direkt zum Eintrag im Persönlichen Assistenten.`,
    `<b>Dazu in anderen Integrationen (peBs-Verbund, neu in 1.15):</b> Im peBs Assistenten steht unter jedem offenen Tankbeleg und jeder Tankzahlung („Zu entscheiden“) eingeklappt eine Zeile „Dazu in anderen Integrationen“ – antippen zeigt, was die anderen peBs-Integrationen dazu wissen: die Buchung aus peBs Kontoauszüge mit Verwendungszweck, einen Kassenzettel aus peBs Einkäufe zur selben Zahlung (dann ist es eher kein Tankbeleg), das Dokument im Assistenten. Umgekehrt steht unter dem Beleg-Dokument im Assistenten und unter der Tankbuchung die Tankung von hier. Das Fahrtenbuch liest dafür nur, es ändert nichts.`,
    `<b>Ansicht bleibt stehen (neu in 1.13):</b> Was du antippst, bleibt an seiner Stelle auf dem Bildschirm – auch wenn die Karte neu zeichnet oder kurz lädt. Verschwindet es (etwa weil es erledigt ist), rückt das Nächste an seinen Platz. Aufgeklapptes rollt nur so weit ins Bild, dass sein Anfang zu sehen ist – nie mehr von selbst ganz nach oben. Sobald du selbst rollst, hält die Karte nichts mehr fest.`,
  ]);
}

export function hilfeTabHtml(m) {
  const e = esc(NAMEN.e);
  const v = esc(NAMEN.v);
  const titel = "So funktioniert's";
  if (m.tab === "laden") return hilfeHtml(m, "laden", titel, [
    `Zuhause zählt eine Ladung vom Anstecken bis zum Abstecken an der Wallbox, mit den kWh vom Zähler der Wallbox und dem Sonnenanteil von evcc. Unterwegs erkennt das Fahrtenbuch Ladungen am Ladestecker des Autos und schätzt die kWh.`,
    `Fehlt der Preis einer Ladung unterwegs: antippen, kWh und Preis eintragen und auf Wunsch „Preis für diesen Ort merken“.`,
    `Sind Laderechnungen eingeschaltet, sucht das Fahrtenbuch in Gmail (z. B. EnBW mobility+, Chargemap) und trägt eindeutige Beträge selbst ein; unsichere Treffer kommen als Vorschlag.`,
    `Je Ladung steht auch der Verbrauch seit der letzten Ladung – ab Steckdose, also mit Ladeverlusten.`,
    `Der Balken zeigt, woher der Strom im Monat kam: Sonne, Netz zuhause, kostenlos oder unterwegs.`,
  ]);
  if (m.tab === "tanken" && m.assistent) return hilfeHtml(m, "tanken", titel, [
    `„Tanken“ öffnet den Upload im peBs Assistent: Foto oder PDF vom Beleg. Paperless liest ihn, das Fahrtenbuch macht daraus eine Tankung für den ${v} – eingetragen wird im Assistenten, meist fehlt nur der km-Stand. Ab der zweiten Volltankung steht hier der Verbrauch.`,
    `Ohne Beleg: „ohne Beleg“ öffnet die Maske mit Datum, km-Stand, Litern und Preis.`,
    `Neue Tankbelege (auch E-Belege der Tankstellen-App, alle 20 Minuten aus Paperless) und Tankzahlungen laut peBs Kontoauszüge ohne passende Tankung stehen hier nur als Hinweis. Antippen springt in den peBs Assistent: Dort trägst du sie ein oder verwirfst sie („Kein Tankbeleg“, z. B. Waschanlage oder anderes Auto) – oben im Assistenten geht es wieder hierher zurück.`,
    `Als Tankbeleg zählt ein Dokument aus Paperless nur, wenn Liter × €/l den Betrag ergibt und „l“ an der Menge oder „€/l“ am Preis steht – Lohnabrechnungen (Faktor 1,000), Kassenbons mit „kg x €/kg“ oder Ladebelege mit kWh zählen nicht. Belege, die älter als 60 Tage sind, hängt es nur an eine passende Tankung – eine neue Tankung schlägt es dafür nicht vor.`,
    `Mehrere kleine Zahlungen an dieselbe Stelle (Waschanlage, Shop)? Dann schlägt das Fahrtenbuch im Assistenten eine Regel vor: Zahlungen an diesen Empfänger bis zu einem Betrag gelten künftig von selbst als „Kein Tankbeleg“. Regeln stehen dort unter „Verworfen“ zum Löschen.`,
    `<b>Fehlt ein Tankbeleg?</b> (neu in 1.19) Zwischen zwei Volltankungen vergleicht das Fahrtenbuch Liter und Kilometer. Liegt der Verbrauch unter 70 % des üblichen und fehlen mindestens 10 Liter, wurde vermutlich eine Tankung vergessen. Der Zeitraum zählt dann vorerst nicht im Verbrauch und in den €/100 km. Du entscheidest: eine passende Abbuchung aus peBs Kontoauszüge nachtragen (die Liter werden aus Betrag und Literpreis geschätzt, ein km-Stand ist nicht nötig), ohne Beleg mit Betrag oder Litern nachtragen, „Zeitraum nicht mitrechnen“ oder „Stimmt so“. Taucht der Beleg später auf, fragt der Assistent „Ist das doppelt?“ – „Ja“ übernimmt die echten Liter. „€/100 km“ sind die Kosten je 100 km, nicht je Liter.`,
    `Eine Tankung antippen öffnet die Maske zum Ändern. Einen Beleg dazu lädst du dort über den Assistenten hoch – passen Liter und Tag, hängt das Fahrtenbuch ihn selbst an. Gespeicherte Tankungen ändert das Fahrtenbuch nie selbst.`,
  ]);
  if (m.tab === "tanken") return hilfeHtml(m, "tanken", titel, [
    `„Tanken“ öffnet die Maske für den ${v}: Datum, km-Stand, Liter und Preis. Ab der zweiten Volltankung steht hier der Verbrauch.`,
    `Beleg: „Foto vom Beleg“ oder „Bild oder PDF“. Mit Paperless-ngx wird er dort abgelegt, Liter, €/l und Betrag werden gelesen und eingetragen. Gespeicherte Tankungen ändert das Fahrtenbuch nie selbst – beim Bearbeiten gibt es dafür „Werte übernehmen“.`,
    `<b>Fehlt ein Tankbeleg?</b> (neu in 1.19) Zwischen zwei Volltankungen vergleicht das Fahrtenbuch Liter und Kilometer. Liegt der Verbrauch unter 70 % des üblichen und fehlen mindestens 10 Liter, wurde vermutlich eine Tankung vergessen. Der Zeitraum zählt dann vorerst nicht im Verbrauch und in den €/100 km. Du entscheidest: eine passende Abbuchung aus peBs Kontoauszüge nachtragen (die Liter werden aus Betrag und Literpreis geschätzt, ein km-Stand ist nicht nötig), ohne Beleg mit Betrag oder Litern nachtragen, „Zeitraum nicht mitrechnen“ oder „Stimmt so“. Taucht der Beleg später auf, fragt der Assistent „Ist das doppelt?“ – „Ja“ übernimmt die echten Liter. „€/100 km“ sind die Kosten je 100 km, nicht je Liter.`,
    `Neue Tankbelege in Paperless (z. B. E-Belege der Tankstellen-App) prüft es alle 20 Minuten: Passt einer zu einer Tankung ohne Beleg, hängt er dort; sonst steht er hier als Vorschlag – antippen, km-Stand eintragen, speichern. Verwerfen lässt er sich auch (in Paperless bleibt er).`,
    `Als Tankbeleg zählt ein Dokument aus Paperless nur, wenn Liter × €/l den Betrag ergibt und „l“ an der Menge oder „€/l“ am Preis steht – Lohnabrechnungen (Faktor 1,000), Kassenbons mit „kg x €/kg“ oder Ladebelege mit kWh zählen nicht. Belege, die älter als 60 Tage sind, hängt es nur an eine passende Tankung – eine neue Tankung schlägt es dafür nicht vor.`,
    m.konto ? `Tankzahlungen laut peBs Kontoauszüge aus den letzten 60 Tagen ohne passende Tankung stehen oben: antippen zum Eintragen, ✕ = kein Tankbeleg (z. B. Waschanlage oder anderes Auto). Gespeichert wird von den Kontodaten nur, was du verworfen hast.` : "",
  ]);
  if (m.tab === "uebersicht") return hilfeHtml(m, "uebersicht", titel, [
    `Für den gewählten Monat und insgesamt: Kilometer, Verbrauch und Kosten je 100 km und der Vergleich ${e} ↔ ${v} – was hätten dieselben Kilometer mit dem anderen Auto gekostet?`,
    `„Woher kam der Strom?“ teilt die geladene Energie nach Sonne, Netz zuhause, kostenlos und unterwegs auf.`,
    `„Nach Monaten“ stellt beide Autos Monat für Monat nebeneinander.`,
    `Unter jedem Vergleich, dem Strom-Balken und „Nach Monaten“: <b>Kopieren</b>, <b>Teilen</b>, <b>Als Aufgabe</b> und <b>Claude fragen</b> – z. B. „Lohnt sich der Verbrenner noch?“ an Claude.`,
  ]);
  if (m.tab === "summen") return hilfeHtml(m, "summen", titel, [
    `Geladene kWh oder bezahlte Euro je Tag (im Monat oben), je Monat oder je Jahr – als Diagramm und Tabelle.`,
    `„Nach Ort“ teilt in kostenlos, Zuhause und Auswärts, „Nach Kosten“ in kostenlos (Sonne zuhause), kostengünstig (Netz zuhause) und teuer (auswärts bezahlt).`,
    `Sonnenstrom zählt hier als kostenlos, im Tab „Laden“ mit dem Wert aus den Einstellungen. Ladungen ohne Preis zählen bei den kWh mit, bei den Euro noch nicht.`,
    `Unter der Aufteilung: <b>Kopieren</b>, <b>Teilen</b>, <b>Als Aufgabe</b> und <b>Claude fragen</b>.`,
  ]);
  return hilfeHtml(m, "fahrten", titel, [
    `Fahrten mit dem ${e} nach Tagen: Start → Ziel, Kilometer, Akku vorher → nachher, Verbrauch und Kosten. Start und Ziel heißen wie die Zone, wie ein selbst benannter Ort oder „unterwegs, X km von zuhause“.`,
    `Der Verbrauch kommt aus dem Verbrauchszähler des Autos; mit „≈“ ist er aus den Akku-Prozenten geschätzt. „~“ vor der Uhrzeit heißt, Beginn oder Ende sind nicht genau bekannt.`,
    `Antippen: Start und Ziel benennen (auf Wunsch für alle Fahrten an diesem Ort), Fahrer und Notiz eintragen oder die Fahrt löschen.`,
  ]);
}

function offenIcon(t) {
  if (/lädt/.test(t)) return "mdi:ev-station";
  if (/Wallbox/.test(t)) return "mdi:power-plug";
  return "mdi:car";
}

// ---------- Darstellung der Karte (liefert HTML-Text) ----------

export function kachelnHtml(m) {
  const d = m.daten;
  const mg = d.summe_monat.mg;
  const steck = istZahl(mg.verbrauch_steckdose);
  const v = steck ? mg.verbrauch_steckdose : mg.verbrauch_akku;
  const a = astraWerte(d, m.annahme);
  const am = d.summe_monat.astra || {};
  const aSub =
    a.art === "monat" ? `${km(am.km)} · ${am.tankungen} Tankung${am.tankungen === 1 ? "" : "en"}${am.luecken_km ? ` · ${km(am.luecken_km)} nicht mitgerechnet` : ""}`
      : a.art === "gesamt" ? "gesamt"
        : a.art === "annahme" ? "angenommener Verbrauch"
          : "noch keine Tankung";
  const ca = a.art === "annahme" ? "≈" : "";
  return `<div class="kacheln">
  <button class="kachel" data-a="tab" data-v="fahrten">
    <div class="kl">${icon("mdi:car-electric")}<span>${esc(NAMEN.e)}</span></div>
    <div class="kw"><b>${zahl(v, 1)}</b><span>kWh/100 km</span></div>
    <div class="kw"><b>${zahl(mg.eur_100, 2)}</b><span>€/100 km</span></div>
    <div class="ks">${esc(km(mg.km))}${steck ? " · ab Steckdose" : istZahl(v) ? " · laut Auto" : ""}</div>
  </button>
  <button class="kachel" data-a="tab" data-v="tanken">
    <div class="kl">${icon("mdi:gas-station")}<span>${esc(NAMEN.v)}</span></div>
    <div class="kw"><b>${ca}${zahl(a.l100, 1)}</b><span>l/100 km</span></div>
    <div class="kw"><b>${ca}${zahl(a.eur100, 2)}</b><span>€/100 km</span></div>
    <div class="ks">${esc(aSub)}</div>
  </button>
</div>`;
}

export function fahrtZeileHtml(f) {
  const ca = f.ca ? "~" : "";
  const plus = tagVon(f.ende) && tagVon(f.ende) !== tagVon(f.start) ? "<sup>+1</sup>" : "";
  const teile = [`${f.akku_start_geschaetzt ? "≈" : ""}${pct(f.akku_start)} → ${pct(f.akku_ende)}`];
  if (f.laden_dazwischen) teile.push("zwischendurch geladen");
  else if (istZahl(f.kwh_100)) teile.push(`${f.kwh_quelle === "aus Akku-%" ? "≈" : ""}${zahl(f.kwh_100, 1)}${NB}${KWH100}`);
  if (istZahl(f.eur)) teile.push(eur(f.eur));
  return `<div class="z" data-a="fahrt" data-id="${esc(f.id)}" role="button" tabindex="0">
  <div class="zt"><b>${ca}${esc(hm(f.start))}</b><span>${ca}${esc(hm(f.ende))}${plus}</span></div>
  <div class="zm">
    <div class="z1"><span class="weg">${esc(f.von || "?")} → ${esc(f.nach || "?")}</span></div>
    <div class="z2"><span>${esc(teile.join(" · "))}</span>${f.fahrer ? `<span class="chip">${esc(f.fahrer)}</span>` : ""}${f.notiz ? icon("mdi:note-text-outline") : ""}</div>
  </div>
  <div class="zr">${esc(km(f.km))}</div>
</div>`;
}

export function fahrtenHtml(m) {
  const d = m.daten;
  const liste = d.fahrten || [];
  const s = d.summe_monat.mg;
  if (!liste.length) return `<div class="leer">Keine Fahrten im ${esc(monatText(m.monat))}.</div>`;
  const kopf = [`${s.fahrten} Fahrt${s.fahrten === 1 ? "" : "en"}`, km(s.km)];
  if (istZahl(s.verbrauch_akku)) kopf.push(`Ø ${zahl(s.verbrauch_akku, 1)}${NB}${KWH100} laut Auto`);
  if (istZahl(s.fahrkosten)) kopf.push(`Strom ${eur(s.fahrkosten)}`);
  let html = `<div class="summe">${esc(kopf.join(" · "))}</div>`;
  for (const g of gruppieren(liste, (f) => tagVon(f.start))) {
    const kosten = g.eintraege.some((f) => istZahl(f.eur)) ? " · " + eur(summeVon(g.eintraege, "eur")) : "";
    html += `<div class="tag-kopf"><span>${esc(tagTitel(g.k, m.heute))}</span><span>${esc(km(summeVon(g.eintraege, "km")) + kosten)}</span></div>`;
    html += g.eintraege.map(fahrtZeileHtml).join("");
  }
  return html;
}

export function ladungZeileHtml(l) {
  const badges = [];
  if (l.dc) badges.push(`<span class="badge">DC</span>`);
  if (l.art === "zuhause" && istZahl(l.sonne_pct) && Number(l.sonne_pct) >= 1) badges.push(`<span class="badge">${icon("mdi:white-balance-sunny")}${esc(pct(l.sonne_pct))}</span>`);
  const teile = [`${pct(l.akku_vor)} → ${l.akku_nach_geschaetzt ? "≈" : ""}${pct(l.akku_nach)}`];
  if (istZahl(l.kwh)) teile.push(`${l.kwh_quelle === "geschätzt" ? "≈" : ""}${zahl(l.kwh, 1)}${NB}kWh`);
  let rechts;
  if (istZahl(l.eur)) rechts = Number(l.eur) === 0 ? `<span class="gratis">kostenlos</span>` : esc(eur(l.eur));
  else rechts = istZahl(l.kwh) ? `<span class="badge warn">${icon("mdi:tag-outline")}Preis?</span>` : "–";
  const seit = istZahl(l.km_seit) ? `seit letzter Ladung ${km(l.km_seit)}${istZahl(l.verbrauch_seit) ? " · " + zahl(l.verbrauch_seit, 1) + NB + KWH100 : ""}` : "";
  return `<div class="z" data-a="ladung" data-id="${esc(l.id)}" role="button" tabindex="0">
  <div class="zt"><b>${esc(hm(l.start))}</b><span>${esc(hm(l.ende))}${tagVon(l.ende) && tagVon(l.ende) !== tagVon(l.start) ? "<sup>+1</sup>" : ""}</span></div>
  <div class="zm">
    <div class="z1"><span class="weg">${esc(l.ort || "?")}</span>${badges.join("")}</div>
    <div class="z2"><span>${esc(teile.join(" · "))}</span>${l.notiz ? icon("mdi:note-text-outline") : ""}</div>
    ${seit ? `<div class="z3">${esc(seit)}</div>` : ""}
  </div>
  <div class="zr">${rechts}</div>
</div>`;
}

export function energieBalkenHtml(e) {
  if (!(e.summe > 0)) return "";
  const teile = e.teile.filter((t) => t.kwh > 0);
  const text = (t) => `${t.name}: ${zahl(t.kwh, 1)} kWh (${pct(t.anteil * 100)})`;
  return `<div class="mix">
  <div class="balken" role="img" aria-label="${esc("Geladene Energie – " + teile.map(text).join(", "))}">${teile.map((t) => `<span class="${t.cls}" style="flex-grow:${t.kwh.toFixed(3)}" title="${esc(text(t))}"></span>`).join("")}</div>
  <div class="legende">${teile.map((t) => `<span><i class="${t.cls}"></i>${esc(t.name)} ${esc(zahl(t.kwh, 1))} kWh</span>`).join("")}</div>
</div>`;
}

export function ladenHtml(m) {
  const d = m.daten;
  const s = d.summe_monat.mg;
  const liste = d.ladungen || [];
  if (!liste.length) return `<div class="leer">Keine Ladungen im ${esc(monatText(m.monat))}.</div>`;
  let html = `<div class="summe">${esc(`${s.ladungen} Ladung${s.ladungen === 1 ? "" : "en"} · ${zahl(s.geladen_kwh, 1)} kWh · ${eur(s.ladekosten)} bezahlt`)}</div>`;
  if (s.ohne_preis) {
    html += `<div class="hinweis warn">${icon("mdi:tag-outline")}<span>${s.ohne_preis === 1 ? "Eine Ladung hat" : `${s.ohne_preis} Ladungen haben`} noch keinen Preis – antippen und eintragen.</span></div>`;
  }
  html += energieBalkenHtml(energieTeile(s));
  for (const g of gruppieren(liste, (l) => tagVon(l.start))) {
    const kosten = g.eintraege.some((l) => istZahl(l.eur)) ? " · " + eur(summeVon(g.eintraege, "eur")) : "";
    html += `<div class="tag-kopf"><span>${esc(tagTitel(g.k, m.heute))}</span><span>${esc(zahl(summeVon(g.eintraege, "kwh"), 1) + NB + "kWh" + kosten)}</span></div>`;
    html += g.eintraege.map(ladungZeileHtml).join("");
  }
  return html;
}

export function tankungZeileHtml(t) {
  const d = String(t.datum || "");
  const z2 = [`${t.km_geschaetzt ? "≈" : ""}${km(t.km_stand)}`];
  if (istZahl(t.km_seit)) z2.push(`+${zahl(t.km_seit, 0)} km`);
  let z3;
  if (istZahl(t.l100)) z3 = `${zahl(t.l100, 1)}${NB}l/100${NB}km · ${zahl(t.eur100, 2)}${NB}€/100${NB}km`;
  else if (t.luecke) z3 = t.luecke.status === "aus" ? `Zeitraum nicht mitgerechnet (${zahl(t.luecke.l100, 1)}${NB}l/100${NB}km – Tankung fehlt)` : `Fehlt ein Tankbeleg? Nur ${zahl(t.luecke.l100, 1)}${NB}l/100${NB}km – zählt vorerst nicht mit`;
  else if (t.km_geschaetzt) z3 = `ohne Beleg nachgetragen – ${t.geschaetzt ? "Liter und km-Stand" : "km-Stand"} geschätzt`;
  else z3 = t.voll ? "Verbrauch ab der nächsten Volltankung" : "Teilbetankung – zählt bei der nächsten Volltankung mit";
  return `<div class="z" data-a="tankung" data-id="${esc(t.id)}" role="button" tabindex="0">
  <div class="zt"><b>${esc(d.slice(8, 10))}.${esc(d.slice(5, 7))}.</b><span>${esc(d.slice(0, 4))}</span></div>
  <div class="zm">
    <div class="z1"><span class="weg">${esc(`${t.geschaetzt ? "≈" : ""}${zahl(t.liter, 2)} l · ${t.geschaetzt ? "≈" : ""}${zahl(t.preis_l, 3)}${NB}€/l`)}</span>${t.voll ? "" : `<span class="badge">Teil</span>`}</div>
    <div class="z2"><span>${esc(z2.join(" · "))}</span>${t.beleg ? icon("mdi:receipt-text-outline") : ""}${t.notiz ? icon("mdi:note-text-outline") : ""}</div>
    <div class="z3${t.luecke && t.luecke.status === "offen" ? " luecke" : ""}">${esc(z3)}</div>
  </div>
  <div class="zr">${esc(eur(t.eur))}</div>
</div>`;
}

export function vorschlaegeVon(daten) {
  const v = daten && daten.tankbelege && daten.tankbelege.vorschlaege;
  return Array.isArray(v) ? v : [];
}

// Tankzahlung laut Konto ohne Tankung (aus fahrtenbuch.assistent_offen, Gruppe tankzahlungen): antippen = Maske,
// ✕ = kein Tankbeleg (verwerfen). Nur ohne peBs Assistent – mit ihm wird dort entschieden.
export function kontoZeileHtml(b) {
  const tag = String(b.datum || "");
  return `<div class="z vz" data-a="konto-tanken" data-id="${esc(b.id)}" role="button" tabindex="0">
  <div class="zt"><b>${esc(tag.slice(8, 10))}.${esc(tag.slice(5, 7))}.</b><span>${esc(tag.slice(0, 4))}</span></div>
  <div class="zm">
    <div class="z1"><span class="weg">${esc(b.titel || "Tankstelle")}</span></div>
    <div class="z3">${esc(b.unter || "")}</div>
  </div>
  <div class="zr">${esc(eur(b.betrag))}</div>
  <button class="icon" data-a="konto-weg" data-id="${esc(b.id)}" title="Kein Tankbeleg – verwerfen" aria-label="Kein Tankbeleg – verwerfen">${icon("mdi:close")}</button>
</div>`;
}

// Hinweis, der in den peBs Assistent springt (dort wird entschieden)
export function sprungHtml(a, ic, text, art = "") {
  return `<div class="vorschlaege sprung${art ? " " + art : ""}" data-a="${a}" role="button" tabindex="0"><div class="v-kopf">${icon(ic)}<span>${esc(text)}</span>${icon("mdi:chevron-right", "sprung-pfeil")}</div></div>`;
}

// Ab 1.19.0: Zeiträume, in denen vermutlich ein Tankbeleg fehlt (Liter passen nicht zu den Kilometern)
export function lueckenVon(daten) {
  return ((daten && daten.tankungen) || []).filter((t) => t.luecke && t.luecke.status === "offen");
}

// Ohne peBs Assistent wird gleich hier entschieden: Frage, Hinweis und Knöpfe aus fahrtenbuch.assistent_offen
export function lueckeHtml(e) {
  const kn = (e.aktionen || []).map((x) => `<button class="link-knopf" data-a="luecke" data-id="${esc(e.id)}" data-v="${esc(x.key)}">${esc(x.name)}</button>`).join("");
  return `<div class="vorschlaege"><div class="v-kopf">${icon("mdi:gas-station-off-outline")}<span>${esc(e.titel)}</span></div><div class="klein">${esc(e.unter)}<br>${esc(e.hinweis).replace(/\n/g, "<br>")}</div><div class="l-knoepfe">${kn}</div></div>`;
}

// Zahl offener Einträge im Tab „Tanken“ (Belege ohne Tankung, Tankzahlungen ohne Eintrag, fehlende Tankbelege)
export function tankenOffen(m) {
  return vorschlaegeVon(m.daten).length + (m.konto ? Number(m.konto.anzahl) || 0 : 0) + lueckenVon(m.daten).length;
}

// Vorschlag: Beleg ohne Tankung (aus Paperless oder hochgeladen, aber nicht gespeichert)
export function vorschlagZeileHtml(v) {
  const w = v.werte || {};
  const tag = /^\d{4}-\d{2}-\d{2}$/.test(String(v.datum || "")) ? datumKurz(v.datum) : "";
  const kopf = [tag, w.tankstelle || ""].filter(Boolean).join(" · ") || "Tankbeleg";
  const werte = belegWerteText(w) || (v.status === "fehler" ? "noch nicht gelesen" : "Werte nicht lesbar – beim Eintragen selbst ergänzen");
  const herkunft = v.quelle === "paperless" ? "aus Paperless" : "hochgeladen, Tankung noch nicht gespeichert";
  return `<div class="z vz" data-a="vorschlag" data-id="${esc(v.id)}" role="button" tabindex="0">
  <div class="zm">
    <div class="z1"><span class="weg">${esc(kopf)}</span></div>
    <div class="z2"><span>${esc(werte)}</span></div>
    <div class="z3">${esc(herkunft)}</div>
  </div>
  <button class="icon" data-a="vorschlag-weg" data-id="${esc(v.id)}" title="Verwerfen" aria-label="Verwerfen">${icon("mdi:close")}</button>
</div>`;
}

export function tankenHtml(m) {
  const d = m.daten;
  const liste = d.tankungen || [];
  const g = d.summe_gesamt.astra || {};
  const vorschlaege = vorschlaegeVon(d);
  const a = !!m.assistent;
  let html = `<div class="leiste"><button class="knopf" data-a="tanken-neu"${a ? ' title="Beleg hochladen – der peBs Assistent liest Liter und Preis"' : ""}>${icon("mdi:plus")}Tanken</button>`;
  if (a) html += `<button class="link-knopf" data-a="tanken-ohne" title="Tankung ohne Beleg eintragen">ohne Beleg</button>`;
  if (istZahl(g.l100)) html += `<span class="klein">gesamt ${esc(zahl(g.l100, 1))}${NB}l/100${NB}km · ${esc(zahl(g.eur100, 2))}${NB}€/100${NB}km</span>`;
  html += `</div>`;
  if (vorschlaege.length) {
    const titel = vorschlaege.length === 1 ? "Neuer Tankbeleg" : `${vorschlaege.length} neue Tankbelege`;
    if (a) html += sprungHtml("assistent-belege", "mdi:receipt-text-plus-outline", `${titel} ohne Tankung – antippen zum Eintragen (km-Stand)`);
    else html += `<div class="vorschlaege"><div class="v-kopf">${icon("mdi:receipt-text-plus-outline")}<span>${esc(titel)} – antippen, km-Stand eintragen, speichern</span></div>${vorschlaege.map(vorschlagZeileHtml).join("")}</div>`;
  }
  const kz = m.konto ? Number(m.konto.anzahl) || 0 : 0;
  if (kz) {
    const titel = kz === 1 ? "Eine Tankzahlung" : `${kz} Tankzahlungen`;
    if (a) html += sprungHtml("assistent-zahlungen", "mdi:bank-outline", `${titel} laut Konto ohne Eintrag (letzte 60 Tage) – antippen zum Entscheiden`, "konto");
    else if (m.konto.eintraege) html += `<details class="vorschlaege konto"><summary class="v-kopf">${icon("mdi:bank-outline")}<span>${esc(titel)} laut Konto ohne Eintrag (letzte 60 Tage) – antippen zum Eintragen</span></summary>${m.konto.eintraege.map(kontoZeileHtml).join("")}<div class="klein">Aus „peBs Kontoauszüge“. Getankt für ein anderes Auto, Waschanlage oder Shop? ✕ = kein Tankbeleg – die Zahlung verschwindet von hier.</div></details>`;
  }
  const luecken = lueckenVon(d);
  if (luecken.length) {
    if (a) html += sprungHtml("assistent-luecken", "mdi:gas-station-off-outline", `${luecken.length === 1 ? "Hier fehlt vermutlich ein Tankbeleg" : `${luecken.length} Tankbelege fehlen vermutlich`} – antippen zum Entscheiden`);
    else html += (m.luecken || []).map(lueckeHtml).join("");
  }
  if (!liste.length) {
    const wie = a ? "Beim Tanken „+ Tanken“ antippen und den Beleg fotografieren" : "Beim Tanken Liter, km-Stand und Preis eintragen";
    return `${html}<div class="leer">Noch keine Tankung eingetragen.<br>${wie} – ab der zweiten Volltankung steht hier der Verbrauch.</div>`;
  }
  return html + `<div class="klein liste-info">alle Tankungen (${esc(NAMEN.v)})</div>` + liste.map(tankungZeileHtml).join("");
}

function vergleichTabelle(s, av) {
  const mg = s.mg;
  const a = s.astra || {};
  const hatAstra = Number(a.tankungen) > 0;
  const mgV = istZahl(mg.verbrauch_steckdose) ? `${zahl(mg.verbrauch_steckdose, 1)}${NB}kWh` : istZahl(mg.verbrauch_akku) ? `${zahl(mg.verbrauch_akku, 1)}${NB}kWh` : "–";
  const aV = istZahl(a.l100) ? `${zahl(a.l100, 1)} l` : av && av.art === "annahme" ? `≈${zahl(av.l100, 1)} l` : "–";
  const aE = istZahl(a.eur100) ? eur(a.eur100) : av && av.art === "annahme" ? `≈${eur(av.eur100)}` : "–";
  const zeilen = [
    ["Strecke", km(mg.km), hatAstra && Number(a.km) > 0 ? km(a.km) : "–"],
    ["Verbrauch je 100 km", mgV, aV],
    ["Kosten je 100 km", istZahl(mg.eur_100) ? eur(mg.eur_100) : "–", aE],
    ["Geladen / getankt", `${zahl(mg.geladen_kwh, 1)}${NB}kWh`, hatAstra ? `${zahl(a.liter, 1)} l` : "–"],
    ["Bezahlt", eur(mg.ladekosten), hatAstra ? eur(a.eur) : "–"],
  ];
  return `<table class="vgl"><thead><tr><th></th><th>${esc(NAMEN.e)}</th><th>${esc(NAMEN.v)}</th></tr></thead><tbody>${zeilen
    .map((z) => `<tr><td>${esc(z[0])}</td><td>${esc(z[1])}</td><td>${esc(z[2])}</td></tr>`)
    .join("")}</tbody></table>`;
}

// Leiste „Weitergeben“ (Kopieren, Teilen, Als Aufgabe, Claude fragen) – nur in der Karte (m.wg), Text aus der Anzeige
function wgHtml(m, id, titel, bereich = ".block", kompakt = false) {
  return m && typeof m.wg === "function" ? m.wg(id, titel, bereich, kompakt) : "";
}

function blockHtml(titel, s, av, m) {
  const mg = s.mg;
  const v = vergleich(mg, av);
  const notizen = [];
  if (istZahl(mg.verbrauch_steckdose) && istZahl(mg.verbrauch_akku)) {
    notizen.push(`Verbrauch ${NAMEN.e} ab Steckdose: gemessen über ${km(mg.steckdose_km)} von Ladung zu Ladung. Der Verbrauchszähler des Autos zeigt ${zahl(mg.verbrauch_akku, 1)}${NB}${KWH100}.`);
  } else if (!istZahl(mg.verbrauch_steckdose) && istZahl(mg.verbrauch_akku)) {
    notizen.push(`Verbrauch ${NAMEN.e} laut Verbrauchszähler des Autos (für den Wert ab Steckdose fehlen noch Ladungen).`);
  }
  if (mg.ohne_preis) notizen.push(`${mg.ohne_preis === 1 ? "Eine Ladung hat" : `${mg.ohne_preis} Ladungen haben`} noch keinen Preis.`);
  return `<div class="block">
  <h3>${esc(titel)}</h3>
  ${vergleichTabelle(s, av)}
  ${v ? `<p class="fazit">${icon("mdi:scale-balance")}<span>${esc(vergleichText(v, av))}</span></p>` : ""}
  ${notizen.length ? `<p class="klein notiz">${esc(notizen.join(" "))}</p>` : ""}
  ${wgHtml(m, `vergleich:${titel}`, `${NAMEN.e} gegen ${NAMEN.v}: ${titel}`)}
</div>`;
}

export function uebersichtHtml(m) {
  const d = m.daten;
  const av = astraVergleich(d, m.annahme);
  let html = blockHtml(monatText(m.monat), d.summe_monat, av, m);
  const e = energieTeile(d.summe_monat.mg);
  if (e.summe > 0) html += `<div class="block"><h3>Woher kam der Strom? (${esc(monatText(m.monat))})</h3>${energieBalkenHtml(e)}${wgHtml(m, `strom:${m.monat}`, `Woher kam der Strom? (${monatText(m.monat)})`, ".block", true)}</div>`;
  if (JSON.stringify(d.summe_gesamt) !== JSON.stringify(d.summe_monat)) html += blockHtml("Gesamt", d.summe_gesamt, av, m);
  const monate = (d.uebersicht || []).slice().sort((x, y) => (x.monat < y.monat ? 1 : -1));
  if (monate.length > 1) {
    html += `<div class="block"><h3>Nach Monaten</h3>${monate
      .map((x) => {
        const mg = x.mg;
        const a = x.astra || {};
        const mgT = `${NAMEN.e} ${km(mg.km)}${istZahl(mg.eur_100) ? " · " + zahl(mg.eur_100, 2) + NB + "€/100" + NB + "km" : ""}`;
        const aT = Number(a.tankungen) > 0 ? `${NAMEN.v} ${zahl(a.liter, 1)}${NB}l · ${eur(a.eur)}${istZahl(a.l100) ? " · " + zahl(a.l100, 1) + NB + "l/100" + NB + "km" : ""}` : `${NAMEN.v} –`;
        return `<div class="mz"><span class="mn">${esc(monatText(x.monat))}</span><span>${esc(mgT)}</span><span>${esc(aT)}</span></div>`;
      })
      .join("")}${wgHtml(m, "monate", "Nach Monaten", ".block", true)}</div>`;
  }
  return html;
}

// ---------- Summen je Tag, Monat und Jahr (Tab „Summen“) ----------

// Zwei Sichten auf dieselben Ladungen. Reihenfolge = Stapel von unten nach oben und Legende.
// Farben: „Nach Ort“ wie die Ladeorte im Tab „Laden“ (kostenloser Ladeort, Netz zuhause, unterwegs);
// „Nach Kosten“ ist geordnet und bekommt deshalb Abstufungen eines Farbtons (hell = kostenlos, dunkel = teuer).
export const SICHTEN = {
  ort: {
    name: "Nach Ort",
    teile: [
      { k: "firma", name: "kostenlos", kopf: "kostenlos", zusatz: "kostenlos", cls: "o1" },
      { k: "zuhause", name: "Zuhause", kopf: "Zuhause", zusatz: "günstig", cls: "o2" },
      { k: "auswaerts", name: "Auswärts", kopf: "Auswärts", zusatz: "ungünstig", cls: "o3" },
    ],
  },
  kosten: {
    name: "Nach Kosten",
    teile: [
      { k: "frei", name: "kostenlos", kopf: "kostenlos", zusatz: "Sonne zuhause", cls: "k1" },
      { k: "guenstig", name: "kostengünstig", kopf: "kosten&shy;günstig", zusatz: "Netzstrom zuhause", cls: "k2" },
      { k: "teuer", name: "teuer", kopf: "teuer", zusatz: "auswärts bezahlt", cls: "k3" },
    ],
  },
};
const ORT_TEILE = SICHTEN.ort.teile.slice();
export const SICHT_LISTE = [["ort", "Nach Ort"], ["kosten", "Nach Kosten"]];

// Namen übernehmen: Kacheln, Vergleich, Legenden und Summen zeigen dann die eigenen Bezeichnungen.
// Ohne Ort mit kostenlosem Laden entfällt dessen Spalte bei „Nach Ort“.
export function namenSetzen(n) {
  const x = n && typeof n === "object" ? n : {};
  NAMEN.e = String(x.e || "").trim() || "E-Auto";
  NAMEN.v = String(x.v || "").trim() || "Verbrenner";
  NAMEN.firma = String(x.firma || "").trim();
  const firma = NAMEN.firma || "kostenlos";
  ENERGIE[2][1] = firma;
  ORT_TEILE[0].name = firma;
  ORT_TEILE[0].kopf = esc(firma);
  SICHTEN.ort.teile = NAMEN.firma ? ORT_TEILE.slice() : ORT_TEILE.slice(1);
  SICHTEN.kosten.teile[0].zusatz = NAMEN.firma ? `${NAMEN.firma} und Sonne zuhause` : "Sonne zuhause";
  return NAMEN;
}
export const ZEITRAEUME = [["tag", "Tag"], ["monat", "Monat"], ["jahr", "Jahr"]];
export const MASSE = [["kwh", "kWh"], ["eur", "€"]];
export const AW_STANDARD = { sicht: "ort", zeitraum: "tag", mass: "kwh" };
const MON_KURZ = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];

export function awPruefen(aw) {
  const x = { ...AW_STANDARD, ...(aw && typeof aw === "object" ? aw : {}) };
  if (!SICHTEN[x.sicht]) x.sicht = AW_STANDARD.sicht;
  if (!ZEITRAEUME.some(([k]) => k === x.zeitraum)) x.zeitraum = AW_STANDARD.zeitraum;
  if (!MASSE.some(([k]) => k === x.mass)) x.mass = AW_STANDARD.mass;
  return { sicht: x.sicht, zeitraum: x.zeitraum, mass: x.mass };
}

// Eine Ladung (Kurzform aus ladungen_alle) auf die Teile beider Sichten verteilen.
// € = bezahlt: Sonnenstrom zählt 0 € (auch wenn das Fahrtenbuch ihn mit einem Wert ansetzt),
// Der kostenlose Ladeort und Orte mit 0 € sind kostenlos. Ladungen ohne Preis zählen bei den kWh mit
// (offen = Zahl der Ladungen ohne Preis, kb = kWh mit bekanntem Preis für den Durchschnittspreis).
export function ladungAnteile(l) {
  const a = { kwh: {}, eur: {}, offen: {}, kb: {} };
  const plus = (k, kwh, e, offen) => {
    a.kwh[k] = (a.kwh[k] || 0) + kwh;
    a.eur[k] = (a.eur[k] || 0) + e;
    if (offen) a.offen[k] = (a.offen[k] || 0) + 1;
    else a.kb[k] = (a.kb[k] || 0) + kwh;
  };
  const kwh = istZahl(l && l.kwh) ? Math.max(0, Number(l.kwh)) : 0;
  const hatEur = istZahl(l && l.eur);
  const e = hatEur ? Math.max(0, Number(l.eur)) : 0;
  const offen = !hatEur && kwh > 0;
  if (l && l.art === "zuhause") {
    const sonne = istZahl(l.sonne_kwh) ? Math.min(kwh, Math.max(0, Number(l.sonne_kwh))) : 0;
    const bezahlt = hatEur ? Math.max(0, e - (istZahl(l.sonne_eur) ? Math.max(0, Number(l.sonne_eur)) : 0)) : 0;
    plus("zuhause", kwh, bezahlt, offen);
    if (hatEur && bezahlt === 0) plus("frei", kwh, 0, false);
    else {
      if (sonne > 0) plus("frei", sonne, 0, false);
      plus("guenstig", kwh - sonne, bezahlt, offen);
    }
  } else {
    plus(l && l.firma ? "firma" : "auswaerts", kwh, e, offen);
    if (hatEur && e === 0) plus("frei", kwh, 0, false);
    else plus("teuer", kwh, e, offen);
  }
  return a;
}

export function periodeVon(iso, zeitraum) {
  const t = tagVon(iso);
  return zeitraum === "jahr" ? t.slice(0, 4) : zeitraum === "monat" ? t.slice(0, 7) : t;
}

function tageImMonat(monat) {
  const [y, m] = monat.split("-").map(Number);
  return new Date(Date.UTC(y, m, 0)).getUTCDate();
}

// Alle Zeiträume des Bereichs (auch leere): Tag = Tage des gewählten Monats,
// Monat = Monate seines Jahres, Jahr = vom ersten Jahr mit Ladungen bis heute
export function summenAchse(zeitraum, monat, heute, ladungen) {
  const m = /^\d{4}-\d{2}$/.test(monat || "") ? monat : String(heute || "").slice(0, 7);
  if (zeitraum === "tag") {
    return Array.from({ length: tageImMonat(m) }, (_, i) => {
      const k = `${m}-${pad(i + 1)}`;
      return { k, kurz: String(i + 1), titel: datumKurz(k) };
    });
  }
  if (zeitraum === "monat") {
    const y = m.slice(0, 4);
    return MON_KURZ.map((x, i) => ({ k: `${y}-${pad(i + 1)}`, kurz: x, titel: monatText(`${y}-${pad(i + 1)}`) }));
  }
  const jahre = (ladungen || []).map((l) => tagVon(l.t).slice(0, 4)).filter((x) => /^\d{4}$/.test(x)).map(Number);
  const jetzt = Number(String(heute || "").slice(0, 4));
  if (jetzt > 0) jahre.push(jetzt);
  if (!jahre.length) return [];
  const aus = [];
  for (let y = Math.min(...jahre); y <= Math.max(...jahre); y++) aus.push({ k: String(y), kurz: String(y), titel: String(y) });
  return aus;
}

export function bereichText(zeitraum, monat) {
  if (zeitraum === "tag") return `${monatText(monat)} · je Tag`;
  if (zeitraum === "monat") return `${String(monat || "").slice(0, 4)} · je Monat`;
  return "Alle Jahre · je Jahr";
}

// Summen je Zeitraum und für den ganzen Bereich
export function summen(ladungen, sicht, zeitraum, monat, heute) {
  const teile = (SICHTEN[sicht] || SICHTEN.ort).teile;
  const leer = () => ({ kwh: {}, eur: {}, offen: {}, kb: {}, ladungen: 0 });
  const achse = summenAchse(zeitraum, monat, heute, ladungen).map((p) => ({ ...p, ...leer() }));
  const idx = new Map(achse.map((p, i) => [p.k, i]));
  const gesamt = leer();
  const dazu = (z, a) => {
    for (const t of teile) {
      for (const f of ["kwh", "eur", "offen", "kb"]) z[f][t.k] = (z[f][t.k] || 0) + (a[f][t.k] || 0);
    }
    z.ladungen += 1;
  };
  for (const l of ladungen || []) {
    const i = idx.get(periodeVon(l && l.t, zeitraum));
    if (i === undefined) continue;
    const a = ladungAnteile(l);
    dazu(achse[i], a);
    dazu(gesamt, a);
  }
  for (const z of [...achse, gesamt]) {
    for (const t of teile) for (const f of ["kwh", "eur", "offen", "kb"]) z[f][t.k] = z[f][t.k] || 0;
    z.summe_kwh = teile.reduce((s, t) => s + z.kwh[t.k], 0);
    z.summe_eur = teile.reduce((s, t) => s + z.eur[t.k], 0);
    z.offen_n = teile.reduce((s, t) => s + z.offen[t.k], 0);
  }
  return { teile, achse, gesamt };
}

// runde Achsenwerte: Schritt 1/2/2,5/5 × 10^n, höchstens fünf Abschnitte
export function schoeneSkala(max) {
  if (!(max > 0)) return { max: 1, schritt: 1, ticks: [0, 1] };
  const roh = max / 5;
  const p = Math.pow(10, Math.floor(Math.log10(roh)));
  const schritt = [1, 2, 2.5, 5, 10].map((f) => f * p).find((s) => s >= roh - 1e-12);
  const top = Math.ceil(max / schritt - 1e-9) * schritt;
  const ticks = [];
  for (let i = 0; i * schritt <= top + 1e-9; i++) ticks.push(Number((i * schritt).toFixed(6)));
  return { max: top, schritt, ticks };
}

function wertText(x, mass) {
  return mass === "eur" ? eur(x) : `${zahl(x, 1)}${NB}kWh`;
}

function segHtml(key, optionen, wert, label) {
  return `<div class="seg" role="group" aria-label="${esc(label)}">${optionen
    .map(([k, n]) => `<button data-a="aw" data-k="${key}" data-v="${k}" class="${k === wert ? "an" : ""}" aria-pressed="${k === wert}">${esc(n)}</button>`)
    .join("")}</div>`;
}

// Summe des Bereichs je Teil (dient zugleich als Legende): kWh mit Anteil, bezahlte € und Ø-Preis
export function summenBlockHtml(r) {
  const g = r.gesamt;
  const balken = r.teile.filter((t) => g.kwh[t.k] > 0);
  const text = (t) => `${t.name}: ${zahl(g.kwh[t.k], 1)} kWh (${pct((g.kwh[t.k] / g.summe_kwh) * 100)})`;
  const zeilen = r.teile.map((t) => {
    const kwh = g.kwh[t.k];
    const kb = g.kb[t.k];
    const offen = g.offen[t.k];
    const e = g.eur[t.k];
    const schnitt = e > 0 && kb > 0.05 ? `Ø ${zahl((e / kb) * 100, 0)}${NB}ct/kWh` : "";
    const betrag = offen ? (e > 0 ? `${eur(e)} + ${offen}${NB}ohne Preis` : `${offen}${NB}ohne Preis`) : eur(e);
    const rechts = [betrag, schnitt].filter(Boolean).join(" · ");
    return `<div class="st-z"><i class="${t.cls}"></i><span class="st-n">${esc(t.name)}</span><span class="st-w">${esc(zahl(kwh, 1) + NB + "kWh")} <span class="st-p">${esc(g.summe_kwh > 0 ? pct((kwh / g.summe_kwh) * 100) : "–")}</span></span>
  <small>${esc(t.zusatz)}</small><small class="r">${esc(rechts)}</small></div>`;
  });
  const ges = `<div class="st-z ges"><i></i><span class="st-n">zusammen</span><span class="st-w">${esc(zahl(g.summe_kwh, 1) + NB + "kWh")} <span class="st-p">${esc(`${g.ladungen}${NB}Ladung${g.ladungen === 1 ? "" : "en"}`)}</span></span>
  <small></small><small class="r">${esc(`${eur(g.summe_eur)} bezahlt` + (g.offen_n ? ` · ${g.offen_n}${NB}ohne Preis` : ""))}</small></div>`;
  return `<div class="mix"><div class="balken" role="img" aria-label="${esc("Geladene Energie – " + balken.map(text).join(", "))}">${balken
    .map((t) => `<span class="${t.cls}" style="flex-grow:${g.kwh[t.k].toFixed(3)}" title="${esc(text(t))}"></span>`)
    .join("")}</div></div>
<div class="st">${zeilen.join("")}${ges}</div>`;
}

// gestapelte Säulen je Zeitraum (kWh oder €); jede Säule ist Ziel für Zeiger, Antippen und Tastatur
export function saeulenHtml(r, mass) {
  const teile = r.teile;
  const wert = (z, k) => (mass === "eur" ? z.eur[k] : z.kwh[k]);
  const summe = (z) => (mass === "eur" ? z.summe_eur : z.summe_kwh);
  const max = Math.max(0, ...r.achse.map(summe));
  if (!(max > 0)) return `<div class="leer klein">${mass === "eur" ? "In diesem Zeitraum wurde nichts bezahlt." : "In diesem Zeitraum wurde nicht geladen."}</div>`;
  const sk = schoeneSkala(max);
  const nk = sk.schritt < 1 ? (sk.schritt * 10) % 1 ? 2 : 1 : sk.schritt % 1 ? 1 : 0;
  const pos = (v) => ((v / sk.max) * 100).toFixed(2);
  const viele = r.achse.length > 16;
  const y = sk.ticks.map((t) => `<span style="bottom:${pos(t)}%">${esc(zahl(t, nk))}</span>`).join("");
  const gitter = sk.ticks.map((t) => `<i style="bottom:${pos(t)}%"></i>`).join("");
  const saeulen = r.achse
    .map((z, i) => {
      const s = summe(z);
      const segs = teile
        .filter((t) => wert(z, t.k) > 0)
        .map((t) => `<span class="${t.cls}" style="flex-grow:${wert(z, t.k).toFixed(4)}"></span>`)
        .join("");
      const label = `${z.titel}: ${s > 0 ? teile.map((t) => `${t.name} ${wertText(wert(z, t.k), mass)}`).join(", ") + `, zusammen ${wertText(s, mass)}` : "nichts"}`;
      return `<div class="sp" data-a="sp" data-i="${i}"${s > 0 ? ` tabindex="0" aria-label="${esc(label)}"` : ` aria-hidden="true"`}><div class="sb" style="height:${pos(s)}%">${segs}</div></div>`;
    })
    .join("");
  const x = r.achse.map((z, i) => `<span>${!viele || i === 0 || (i + 1) % 5 === 0 ? esc(z.kurz) : ""}</span>`).join("");
  return `<div class="sc">
  <div class="sc-y" aria-hidden="true">${y}</div>
  <div class="sc-p"><div class="sc-g" aria-hidden="true">${gitter}</div><div class="sc-c">${saeulen}</div><div class="sc-tip" hidden></div></div>
  <div class="sc-x" aria-hidden="true">${x}</div>
</div>`;
}

// Tabelle je Zeitraum (neueste zuerst) – dieselben Zahlen wie das Diagramm, ohne Zeigen oder Antippen lesbar
export function summenTabelleHtml(r, zeitraum) {
  const zeilen = r.achse.filter((z) => z.ladungen > 0).reverse();
  if (!zeilen.length) return "";
  const spalte = zeitraum === "tag" ? "Tag" : zeitraum === "monat" ? "Monat" : "Jahr";
  const zelle = (kwh, e, offen) =>
    kwh > 0.049 || e > 0.004
      ? `<td>${esc(zahl(kwh, 1))}<small>${esc(offen && !(e > 0) ? "Preis?" : eur(e) + (offen ? NB + "+?" : ""))}</small></td>`
      : `<td class="nix">–</td>`;
  const kopf = `<tr><th>${spalte}</th>${r.teile.map((t) => `<th><i class="${t.cls}"></i>${t.kopf}</th>`).join("")}<th>Summe</th></tr>`;
  const body = zeilen
    .map((z) => `<tr><td>${esc(zeitraum === "monat" ? MONATE[Number(z.k.slice(5, 7)) - 1] : z.titel)}</td>${r.teile
      .map((t) => zelle(z.kwh[t.k], z.eur[t.k], z.offen[t.k]))
      .join("")}${zelle(z.summe_kwh, z.summe_eur, z.offen_n)}</tr>`)
    .join("");
  const g = r.gesamt;
  const fuss = zeilen.length > 1 ? `<tr class="ges"><td>zusammen</td>${r.teile.map((t) => zelle(g.kwh[t.k], g.eur[t.k], g.offen[t.k])).join("")}${zelle(g.summe_kwh, g.summe_eur, g.offen_n)}</tr>` : "";
  return `<table class="sum"><caption>kWh, darunter bezahlt</caption><thead>${kopf}</thead><tbody>${body}${fuss}</tbody></table>`;
}

export function summenHtml(m) {
  const d = m.daten;
  const aw = awPruefen(m.aw);
  const filter = `<div class="aw-filter">${segHtml("sicht", SICHT_LISTE, aw.sicht, "Sicht")}${segHtml("zeitraum", ZEITRAEUME, aw.zeitraum, "Zeitraum")}</div>`;
  if (!Array.isArray(d.ladungen_alle)) {
    return filter + (m.laedt ? `<div class="leer">Lade alle Ladungen …</div>` : `<div class="leer">Für die Summen braucht die Karte eine neuere Fahrtenbuch-Version.</div>`);
  }
  const r = summen(d.ladungen_alle, aw.sicht, aw.zeitraum, m.monat, m.heute);
  const bereich = bereichText(aw.zeitraum, m.monat);
  let html = filter;
  html += `<div class="aw-kopf"><h3>${esc(bereich)}</h3></div>`;
  if (!r.gesamt.ladungen) {
    const wann = aw.zeitraum === "tag" ? `im ${monatText(m.monat)}` : aw.zeitraum === "monat" ? `${String(m.monat).slice(0, 4)}` : "bisher";
    return html + `<div class="leer">Keine Ladungen ${esc(wann)}.</div>`;
  }
  html += `<div class="summen-teil">${summenBlockHtml(r)}${wgHtml(m, `summen:${aw.sicht}:${aw.zeitraum}:${bereich}`, `Laden ${bereich} (${SICHTEN[aw.sicht] ? SICHTEN[aw.sicht].name : aw.sicht})`, ".summen-teil")}</div>`;
  if (r.gesamt.offen_n) {
    html += `<div class="hinweis warn">${icon("mdi:tag-outline")}<span>${r.gesamt.offen_n === 1 ? "Eine Ladung hat" : `${r.gesamt.offen_n} Ladungen haben`} noch keinen Preis – die kWh zählen mit, die € fehlen noch.</span></div>`;
  }
  const sonneCt = Number((d.einstellungen || {}).sonne_ct);
  if (sonneCt > 0) {
    html += `<p class="klein notiz">Sonnenstrom zählt hier als kostenlos (im Tab „Laden“ mit ${esc(zahl(sonneCt, 1))}${NB}ct je kWh als entgangene Einspeisung).</p>`;
  }
  if (r.achse.length > 1) {
    html += `<div class="aw-kopf"><h3>${aw.mass === "eur" ? "Bezahlt" : "Geladen"} je ${aw.zeitraum === "tag" ? "Tag" : aw.zeitraum === "monat" ? "Monat" : "Jahr"}</h3>${segHtml("mass", MASSE, aw.mass, "Einheit im Diagramm")}</div>`;
    html += `<div class="legende">${r.teile.map((t) => `<span><i class="${t.cls}"></i>${esc(t.name)}</span>`).join("")}</div>`;
    html += saeulenHtml(r, aw.mass);
  } else {
    html += `<p class="klein notiz">Das Diagramm je Jahr erscheint, sobald es Ladungen aus mindestens zwei Jahren gibt.</p>`;
  }
  html += summenTabelleHtml(r, aw.zeitraum);
  return html;
}

export function karteHtml(m) {
  const d = m.daten;
  const monate = d ? [...(d.monate || [])].sort() : [];
  const i = monate.indexOf(m.monat);
  const status = m.fehler
    ? `<div class="status fehler">${icon("mdi:alert-circle-outline")}<span>${esc(m.fehler)}</span></div>`
    : m.meldung
      ? `<div class="status ok">${icon("mdi:check")}<span>${esc(m.meldung)}</span></div>`
      : "";
  const offen = m.offen ? `<div class="offen">${icon(offenIcon(m.offen))}<span>${esc(m.offen)}</span></div>` : "";
  let inhalt;
  if (!d) inhalt = m.fehler ? "" : `<div class="leer">Lade Fahrtenbuch …</div>`;
  else if (m.tab === "laden") inhalt = ladenHtml(m);
  else if (m.tab === "tanken") inhalt = tankenHtml(m);
  else if (m.tab === "uebersicht") inhalt = uebersichtHtml(m);
  else if (m.tab === "summen") inhalt = summenHtml(m);
  else inhalt = fahrtenHtml(m);
  return `<ha-card>
<div class="kopf">
  ${m.cfg.titel ? `<div class="titel">${esc(m.cfg.titel)}</div>` : ""}
  <div class="monat">
    <button class="icon" data-a="monat" data-v="-1" title="Vormonat"${i > 0 ? "" : " disabled"}>${icon("mdi:chevron-left")}</button>
    <span class="mname">${esc(monatText(m.monat))}</span>
    <button class="icon" data-a="monat" data-v="1" title="Nächster Monat"${i >= 0 && i < monate.length - 1 ? "" : " disabled"}>${icon("mdi:chevron-right")}</button>
  </div>
  <span class="spacer"></span>
  ${m.laedt ? `<span class="lade" title="Lade …">${icon("mdi:loading")}</span>` : ""}
</div>
${offen}${status}
${d ? kachelnHtml(m) : ""}
${d && !m.hilfeOben ? hilfeAllgemeinHtml(m) : ""}
<div class="tabs" role="tablist">${TABS.map(([k, n]) => `<button role="tab" data-a="tab" data-v="${k}" class="${m.tab === k ? "an" : ""}" aria-selected="${m.tab === k}">${n}${typeof m.claude === "function" ? m.claude(k) : ""}${k === "tanken" && d && tankenOffen(m) ? `<span class="tab-zahl">${tankenOffen(m)}</span>` : ""}</button>`).join("")}</div>
<div class="inhalt${m.laedt && d && d.monat !== m.monat ? " alt" : ""}">${d && !m.hilfeOben ? hilfeTabHtml(m) : ""}${inhalt}</div>
</ha-card>`;
}

// ---------- Dialoge ----------

function dKopf(titel, d) {
  return `<div class="kopf"><h2>${esc(titel)}</h2><button class="icon" data-a="zu" title="Schließen"${d.busy ? " disabled" : ""}>${icon("mdi:close")}</button></div>`;
}

function dFuss(links, rechts) {
  return `<div class="fuss">${links}<span class="spacer"></span>${rechts}</div>`;
}

function knopf(a, text, cls, d, ic, v) {
  return `<button class="btn${cls ? " " + cls : ""}" data-a="${a}"${v !== undefined ? ` data-v="${esc(v)}"` : ""}${d.busy ? " disabled" : ""}>${ic ? icon(ic) : ""}${esc(text)}</button>`;
}

function feld(label, inhalt) {
  return `<div class="zeile"><label>${esc(label)}</label>${inhalt}</div>`;
}

function eingabe(f, wert, opt = {}) {
  return `<input type="${opt.type || "text"}"${opt.mode ? ` inputmode="${opt.mode}"` : ""} data-f="${f}" value="${esc(wert)}"${opt.ph ? ` placeholder="${esc(opt.ph)}"` : ""} class="${opt.cls || "voll"}" autocomplete="off">`;
}

function schalter(f, an, text, klein) {
  return `<label class="schalter"><input type="checkbox" data-f="${f}"${an ? " checked" : ""}><span>${esc(text)}</span>${klein ? `<small>${esc(klein)}</small>` : ""}</label>`;
}

function wert(label, haupt, neben) {
  return `<div class="wert"><span class="wl">${esc(label)}</span><span class="ww">${haupt}${neben ? `<small>${neben}</small>` : ""}</span></div>`;
}

function fehlerZeile(d) {
  return d.fehler ? `<div class="fehler">${esc(d.fehler)}</div>` : "";
}

// Ort ohne Zone und ohne gemerkten Namen → Name kann für alle Einträge im Umkreis gemerkt werden
export function merkbar(key, lat) {
  return (!key || key === "adresse") && istZahl(lat);
}

function ortFeld(label, k, auto, x, kannMerken) {
  let h = feld(label, eingabe(k, x[k], { ph: auto }));
  if (kannMerken) h += schalter(k + "Merken", x[k + "Merken"], "Name für diesen Ort merken", "gilt dann für alle Fahrten und Ladungen im Umkreis von 150 m");
  return h;
}

function fahrerFeld(wertF, personen) {
  const chips = personen.map((p) => `<button data-a="fahrer" data-v="${esc(p)}" class="${wertF === p ? "an" : ""}">${esc(p)}</button>`).join("");
  return `<div class="zeile"><label>Fahrer</label><div class="chips voll">${chips}${eingabe("fahrer", wertF, { ph: "anderer Name", cls: "frei" })}</div></div>`;
}

function loeschenHtml(d, was, auto) {
  return `${dKopf("Eintrag löschen?", d)}
<div class="inhalt"><p>${esc(was)}</p>
<p class="klein">${auto ? "Automatisch erkannte Einträge kommen nur zurück, wenn du in den Einstellungen „aus dem Verlauf nachtragen“ wählst." : "Das lässt sich nicht rückgängig machen."}</p>
${d.busy ? `<div class="info">Lösche …</div>` : ""}${fehlerZeile(d)}</div>
${dFuss("", knopf("zurueck", "Zurück", "", d) + knopf("del", "Ja, löschen", "rot-voll", d, "mdi:delete"))}`;
}

function quelleLadung(q) {
  if (q === "Wallbox") return "gemessen von der Wallbox";
  if (q === "geschätzt") return "geschätzt aus Akku-%";
  if (q === "eingetragen") return "selbst eingetragen";
  return "";
}

export function fahrtDialogHtml(d, m) {
  const f = d.e;
  const x = d.f;
  if (d.schritt === "loeschen") return loeschenHtml(d, `Fahrt ${f.von} → ${f.nach}, ${datumKurz(tagVon(f.start))} ${hm(f.start)} (${km(f.km)})`, true);
  const ca = f.ca ? "~" : "";
  const min = minutenZwischen(f.start, f.ende);
  const zeit = `${ca}${hm(f.start)} – ${ca}${hm(f.ende)}${tagVon(f.ende) && tagVon(f.ende) !== tagVon(f.start) ? " (+1 Tag)" : ""}${min !== null ? " · " + dauerText(min) : ""}`;
  let h = dKopf(`Fahrt · ${datumLang(tagVon(f.start))}`, d);
  h += `<div class="inhalt">`;
  h += `<div class="info">${icon("mdi:clock-outline")}<span>${esc(zeit)}${f.ca ? "<br><small>Zeiten geschätzt – geparkt meldet sich das Auto oft nur etwa stündlich.</small>" : ""}</span></div>`;
  h += ortFeld("Start", "von", f.von, x, merkbar(f.von_key, f.von_lat));
  h += ortFeld("Ziel", "nach", f.nach, x, merkbar(f.nach_key, f.nach_lat));
  h += fahrerFeld(x.fahrer, m.cfg.personen);
  h += feld("Notiz", eingabe("notiz", x.notiz, { ph: "optional" }));
  h += `<div class="abschnitt">Werte</div>`;
  h += wert("Strecke", esc(km(f.km)), esc(`km-Stand ${zahl(f.km_start, 0)} → ${zahl(f.km_ende, 0)}`));
  h += wert(
    "Akku",
    esc(`${f.akku_start_geschaetzt ? "≈" : ""}${pct1(f.akku_start)} → ${pct1(f.akku_ende)}`),
    esc(f.laden_dazwischen ? "zwischendurch geladen" : istZahl(f.akku_verbraucht) ? `${zahl(f.akku_verbraucht, 1)}% verbraucht` : ""),
  );
  if (!f.laden_dazwischen) {
    h += wert("Energie", esc(istZahl(f.kwh) ? `${zahl(f.kwh, 1)}${NB}kWh` : "–"), esc(f.kwh_quelle === "aus Akku-%" ? "geschätzt aus Akku-%" : f.kwh_quelle || ""));
    h += wert("Verbrauch", esc(istZahl(f.kwh_100) ? `${zahl(f.kwh_100, 1)}${NB}${KWH100}` : "–"), "");
    h += wert("Kosten", esc(eur(f.eur)), esc(istZahl(f.eur_je_pct) ? `Strom im Akku ${zahl(Number(f.eur_je_pct) * 100, 1)}${NB}ct je %` : ""));
  }
  if (f.akku_start_geschaetzt) h += `<div class="info klein">${icon("mdi:information-outline")}<span>Akku beim Start geschätzt: Nach dem Laden hat sich das Auto erst unterwegs wieder gemeldet.</span></div>`;
  if (f.laden_dazwischen) h += `<div class="info klein">${icon("mdi:information-outline")}<span>Am Ende war der Akku voller als am Start – vermutlich wurde zwischendurch geladen. Für diese Fahrt gibt es deshalb keinen Verbrauch.</span></div>`;
  h += fehlerZeile(d);
  h += `</div>`;
  h += dFuss(knopf("loeschen", "Löschen", "rot", d, "mdi:delete"), knopf("zu", "Abbrechen", "", d) + knopf("speichern", "Speichern", "haupt", d));
  return h;
}

export function ladungDialogHtml(d, m) {
  const l = d.e;
  const x = d.f;
  if (d.schritt === "loeschen") return loeschenHtml(d, `Ladung ${l.ort}, ${datumKurz(tagVon(l.start))} ${hm(l.start)}`, true);
  const min = minutenZwischen(l.start, l.ende);
  const zeit = `${hm(l.start)} – ${hm(l.ende)}${tagVon(l.ende) && tagVon(l.ende) !== tagVon(l.start) ? " (+1 Tag)" : ""}${min !== null ? " · " + dauerText(min) : ""}${l.dc ? " · DC-Schnelllader" : ""}`;
  const wb = l.angesteckt ? `<br><small>an der Wallbox ${esc(hm(l.angesteckt))}–${esc(hm(l.abgesteckt))}${tagVon(l.abgesteckt) && tagVon(l.abgesteckt) !== tagVon(l.angesteckt) ? " (+1 Tag)" : ""}</small>` : "";
  let h = dKopf(`Laden · ${datumLang(tagVon(l.start))}`, d);
  h += `<div class="inhalt">`;
  h += `<div class="info">${icon("mdi:clock-outline")}<span>${esc(zeit)}${wb}</span></div>`;
  h += ortFeld("Ort", "ort", l.ort, x, merkbar(l.ort_key, l.lat));
  h += `<div class="abschnitt">Werte</div>`;
  h += wert("Akku", esc(`${pct1(l.akku_vor)} → ${l.akku_nach_geschaetzt ? "≈" : ""}${pct1(l.akku_nach)}`), esc(istZahl(l.akku_plus) ? `+${zahl(l.akku_plus, 1)}%${l.akku_nach_geschaetzt ? " (Endstand geschätzt)" : ""}` : ""));
  h += wert("km-Stand", esc(km(l.km_stand)), "");
  h += wert("Energie", esc(istZahl(l.kwh) ? `${l.kwh_quelle === "geschätzt" ? "≈" : ""}${zahl(l.kwh, 2)}${NB}kWh` : "–"), esc(quelleLadung(l.kwh_quelle)));
  if (l.art === "zuhause") {
    h += wert("Sonne", esc(istZahl(l.sonne_pct) ? pct(l.sonne_pct) : "unbekannt"), esc(istZahl(l.sonne_kwh) && Number(l.sonne_kwh) > 0 ? `${zahl(l.sonne_kwh, 1)} kWh vom eigenen Dach` : ""));
  }
  h += wert(
    "Kosten",
    istZahl(l.eur) ? esc(Number(l.eur) === 0 ? "kostenlos" : eur(l.eur)) : `<span class="warnt">${icon("mdi:tag-outline")}Preis fehlt</span>`,
    esc(istZahl(l.preis_kwh) ? `${zahl(l.preis_kwh, 3)}${NB}€/kWh${l.preis_quelle ? " · " + l.preis_quelle : ""}` : ""),
  );
  if (istZahl(l.km_seit)) {
    h += wert(
      "Seit letzter Ladung",
      esc(`${km(l.km_seit)}${istZahl(l.verbrauch_seit) ? " · " + zahl(l.verbrauch_seit, 1) + NB + KWH100 : ""}`),
      esc(istZahl(l.akku_seit) ? `${zahl(l.akku_seit, 1)}% Akku${istZahl(l.kwh_seit) ? " ≈ " + zahl(l.kwh_seit, 1) + " kWh ab Steckdose" : ""}` : ""),
    );
  }
  h += `<div class="abschnitt">Selbst eintragen</div>`;
  h += feld("Geladen", `${eingabe("kwh", x.kwh, { mode: "decimal", ph: istZahl(l.kwh) ? feldWert(l.kwh) : "", cls: "schmal" })}<span>kWh</span><small class="neben">laut Ladesäule oder Rechnung – leer = automatisch</small>`);
  h += feld("Preis", `${eingabe("preis", x.preis, { mode: "decimal", ph: istZahl(l.preis_kwh) ? feldWert(l.preis_kwh) : "z. B. 0,59", cls: "schmal" })}<span>€/kWh</span>`);
  h += feld("oder Betrag", `${eingabe("betrag", x.betrag, { mode: "decimal", ph: "", cls: "schmal" })}<span>€ gesamt</span>`);
  h += schalter("preisMerken", x.preisMerken, "Preis für diesen Ort merken", "gilt dann für alle Ladungen dort – auch für frühere");
  h += feld("Notiz", eingabe("notiz", x.notiz, { ph: "optional" }));
  h += fehlerZeile(d);
  h += `</div>`;
  h += dFuss(knopf("loeschen", "Löschen", "rot", d, "mdi:delete"), knopf("zu", "Abbrechen", "", d) + knopf("speichern", "Speichern", "haupt", d));
  return h;
}

export function tankenDialogHtml(d, m) {
  const x = d.f;
  const neu = !d.e;
  if (d.schritt === "loeschen") return loeschenHtml(d, `Tankung vom ${datumLang(d.e.datum)}: ${zahl(d.e.liter, 2)} l bei ${km(d.e.km_stand)}`, false);
  const preisInfo = istZahl(m.daten && m.daten.einstellungen && m.daten.einstellungen.benzinpreis) ? `aktueller Benzinpreis: ${zahl(m.daten.einstellungen.benzinpreis, 3)}${NB}€/l` : "";
  let h = dKopf(neu ? `Tanken (${NAMEN.v})` : "Tankung bearbeiten", d);
  h += `<div class="inhalt">`;
  h += `<div class="beleg" data-beleg>${belegInnenHtml(d, m)}</div>`;
  h += feld("Datum", eingabe("datum", x.datum, { type: "date", cls: "mittel" }));
  h += feld("km-Stand", `${eingabe("km", x.km, { mode: "numeric", ph: "z. B. 123456", cls: "mittel" })}<span>km</span>`);
  h += feld("Liter", `${eingabe("liter", x.liter, { mode: "decimal", ph: "z. B. 42,5", cls: "mittel" })}<span>l</span>`);
  h += feld("Preis", `${eingabe("preis", x.preis, { mode: "decimal", ph: "z. B. 1,799", cls: "mittel" })}<span>€/l</span>${preisInfo && neu ? `<small class="neben">${esc(preisInfo)}</small>` : ""}`);
  h += feld("Betrag", `${eingabe("betrag", x.betrag, { mode: "decimal", ph: "wird berechnet", cls: "mittel" })}<span>€</span>`);
  h += `<div class="rechnung" data-hinweis>${esc(tankHinweis(x))}</div>`;
  h += schalter("voll", x.voll, "Vollgetankt", "Der Verbrauch wird zwischen zwei Volltankungen berechnet; Teilbetankungen zählen dabei mit.");
  h += feld("Notiz", eingabe("notiz", x.notiz, { ph: "optional, z. B. Tankstelle" }));
  if (d.frage) h += `<div class="frage">${icon("mdi:alert")}<span>${esc(d.frage)}</span></div>`;
  h += fehlerZeile(d);
  h += `</div>`;
  const links = neu ? "" : knopf("loeschen", "Löschen", "rot", d, "mdi:delete");
  const rechts = d.frage
    ? knopf("korrigieren", "Korrigieren", "", d) + knopf("trotzdem", "Ja, stimmt – speichern", "haupt", d)
    : knopf("zu", "Abbrechen", "", d) + knopf("speichern", "Speichern", "haupt", d);
  return h + dFuss(links, rechts);
}

// Einstellungen – seit 1.21.0 kein Fenster mehr, sondern der Inhalt des blauen Bereichs hinter dem Zahnrad über der Karte.
// Knöpfe tragen hier data-e statt data-a, damit die Klick-Behandlung der Karte (data-a) sie nicht aufgreift.
export function einstellungenHtml(d, m) {
  const x = d.f;
  const daten = m.daten;
  const e = daten.einstellungen || {};
  const k = daten.kalibrierung || {};
  let h = `<div class="fb-einst"><h4>Kosten und Adressen</h4>`;
  h += feld("Sonnenstrom", `${eingabe("sonne", x.sonne, { mode: "decimal", cls: "schmal" })}<span>ct/kWh</span><small class="neben">So viel ist eine kWh vom eigenen Dach wert – Standard 8 ct (entgangene Einspeisevergütung), 0 = gratis.</small>`);
  h += schalter("osm", x.osm, "Adressen über OpenStreetMap nachschlagen", "Orte ohne Zone und ohne eigenen Namen zeigen dann die Adresse. Dafür gehen deren Koordinaten an openstreetmap.org.");
  if ((daten.ortpreise || []).length) {
    h += `<h4>Ladepreise je Ort</h4>`;
    for (const p of daten.ortpreise) {
      h += `<div class="zeile"><label>${esc(p.name)}</label><input type="text" inputmode="decimal" data-op="${esc(p.key)}" value="${esc(x.ortpreise[p.key] ?? "")}" placeholder="unbekannt" class="schmal" autocomplete="off"><span>€/kWh</span></div>`;
    }
    h += `<div class="klein erkl">Leer = Preis unbekannt. Neue Orte bekommen ihren Preis über eine Ladung („Preis für diesen Ort merken“).</div>`;
  }
  if ((daten.orte || []).length) {
    h += `<h4>Benannte Orte</h4>`;
    for (const o of daten.orte) {
      const frage = d.ortLoeschen === o.id;
      h += `<div class="zeile ort"><span class="voll">${esc(o.name)}</span>${frage ? knopf("ort-loeschen-ja", "Wirklich löschen", "rot-voll", d, "mdi:delete", o.id) : knopf("ort-loeschen", "Löschen", "rot", d, "mdi:delete", o.id)}</div>`;
    }
  }
  h += `<h4>Werte aus Home Assistant</h4>`;
  h += wert("Strompreis", esc(`${zahl(e.strompreis_ct, 1)}${NB}ct/kWh`), esc(e.strompreis_quelle || ""));
  h += wert("Benzinpreis", esc(`${zahl(e.benzinpreis, 3)}${NB}€/l`), esc(e.benzinpreis_quelle || ""));
  if (istZahl(m.annahme)) h += wert(`Verbrauch ${NAMEN.v} (Annahme)`, esc(`${zahl(m.annahme, 1)}${NB}l/100${NB}km`), esc((e.annahme_quelle ? e.annahme_quelle + " – " : "") + "gilt, bis zwei Volltankungen eingetragen sind"));
  h += wert("Akku", esc(`${zahl(k.akku, 3)} kWh je %`), esc(`aus ${k.akku_n || 0} Fahrten mit Verbrauchszähler`));
  h += wert("Wallbox", esc(`${zahl(k.wb, 3)} kWh je %`), esc(`aus ${k.wb_n || 0} Ladungen zuhause`));
  h += `<h4>Pflege</h4>`;
  h += `<div class="zeile">${knopf("nachtragen", d.nachtragen ? "Trage nach …" : "Aus dem Verlauf nachtragen", "", d, "mdi:history")}<small class="neben2">sucht in den letzten 10 Tagen nach fehlenden Fahrten und Ladungen</small></div>`;
  if (d.info) h += `<div class="info">${icon("mdi:check")}<span>${esc(d.info)}</span></div>`;
  h += fehlerZeile(d);
  h += `<div class="e-fuss">${knopf("verwerfen", "Änderungen verwerfen", "", d)}${knopf("speichern", "Speichern", "haupt", d, "mdi:content-save-outline")}</div></div>`;
  return h.replace(/ data-a="/g, ' data-e="');
}

export function dialogHtml(d, m) {
  if (d.art === "fahrt") return fahrtDialogHtml(d, m);
  if (d.art === "ladung") return ladungDialogHtml(d, m);
  if (d.art === "tanken") return tankenDialogHtml(d, m);
  return "";
}

const KARTEN_CSS = `
:host { display: block; --fb-s1: #eda100; --fb-s2: #2a78d6; --fb-s3: #eb6834; --fb-s4: #1baf7a;
  --fb-k1: #84b9f3; --fb-k2: #257de0; --fb-k3: #0f4a96; --fb-gitter: #e7e7e7; --fb-achse: #c2c2c2; }
:host(.dunkel) { --fb-s1: #c98500; --fb-s2: #3987e5; --fb-s3: #d95926; --fb-s4: #199e70;
  --fb-k1: #1757ac; --fb-k2: #338ced; --fb-k3: #9dc8f7; --fb-gitter: #303030; --fb-achse: #474747; }
ha-card { padding: 10px 12px 10px; }
.kopf { display: flex; align-items: center; gap: 2px; flex-wrap: wrap; }
.titel { font-size: 1.1em; font-weight: 500; width: 100%; margin: 2px 0 4px; }
.monat { display: flex; align-items: center; }
.mname { font-weight: 500; min-width: 8.6em; text-align: center; }
.spacer { flex: 1; }
.icon { border: 0; background: none; color: var(--secondary-text-color); padding: 8px; border-radius: 50%; cursor: pointer; display: inline-flex; }
.icon[disabled] { opacity: .3; cursor: default; }
.lade { display: inline-flex; color: var(--secondary-text-color); padding: 8px; }
.lade ha-icon { animation: dreh 1s linear infinite; }
@keyframes dreh { to { transform: rotate(360deg); } }
.offen, .status { display: flex; align-items: center; gap: 6px; font-size: .88em; margin: 2px 2px 0; line-height: 1.35; }
.offen { color: var(--primary-color); }
.offen ha-icon, .status ha-icon { --mdc-icon-size: 18px; flex: none; }
.status.ok { color: var(--success-color, #43a047); }
.status.fehler { color: var(--error-color, #db4437); }
.kacheln { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 10px 0 8px; }
.kachel { text-align: left; border: 0; border-radius: 12px; padding: 10px 12px; background: var(--secondary-background-color, rgba(127,127,127,.08)); color: var(--primary-text-color); font: inherit; cursor: pointer; display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.kl { display: flex; align-items: center; gap: 6px; font-size: .88em; color: var(--secondary-text-color); margin-bottom: 3px; }
.kl ha-icon { --mdc-icon-size: 18px; }
.kw { display: flex; align-items: baseline; gap: 5px; white-space: nowrap; }
.kw b { font-size: 1.3em; font-weight: 600; }
.kw span { font-size: .78em; color: var(--secondary-text-color); }
.ks { font-size: .76em; color: var(--secondary-text-color); margin-top: 3px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tabs { display: flex; border: 1px solid var(--divider-color); border-radius: 18px; overflow: hidden; margin: 2px 0 4px; }
.tabs button { flex: 1; border: 0; background: none; color: var(--primary-text-color); padding: 8px 2px; font: inherit; font-size: .92em; cursor: pointer; min-width: 0; }
.tabs button.an { background: var(--primary-color); color: var(--text-primary-color, #fff); }
.inhalt.alt { opacity: .45; }
.summe { font-size: .84em; color: var(--secondary-text-color); margin: 10px 2px 0; line-height: 1.4; }
.tag-kopf { display: flex; justify-content: space-between; gap: 8px; margin: 14px 2px 4px; font-weight: 500; font-size: .86em; color: var(--secondary-text-color); }
.tag-kopf span:last-child { font-weight: 400; white-space: nowrap; }
.z { display: flex; align-items: flex-start; gap: 10px; padding: 9px 10px; border-radius: 10px; background: var(--secondary-background-color, rgba(127,127,127,.08)); margin: 4px 0; cursor: pointer; }
.z:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
.zt { display: flex; flex-direction: column; min-width: 3.3em; font-variant-numeric: tabular-nums; line-height: 1.3; }
.zt b { font-weight: 600; }
.zt span { font-size: .82em; color: var(--secondary-text-color); }
.zt sup { font-size: .75em; margin-left: 1px; }
.zm { flex: 1; min-width: 0; }
.z1 { display: flex; align-items: center; gap: 6px; min-width: 0; }
.weg { font-weight: 500; min-width: 0; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; line-height: 1.3; overflow-wrap: anywhere; }
.z2, .z3 { display: flex; align-items: center; gap: 6px; font-size: .83em; color: var(--secondary-text-color); margin-top: 2px; flex-wrap: wrap; line-height: 1.35; }
.z2 ha-icon { --mdc-icon-size: 15px; }
.zr { font-weight: 600; white-space: nowrap; text-align: right; padding-top: 1px; }
.chip { font-size: .92em; padding: 0 8px; border-radius: 10px; background: rgba(127,127,127,.18); color: var(--primary-text-color); white-space: nowrap; }
.z3.luecke { color: var(--warning-color, #ff9800); font-weight: 500; }
.vorschlaege .l-knoepfe { display: flex; flex-wrap: wrap; gap: 4px 14px; padding: 4px 4px 8px; }
.badge { display: inline-flex; align-items: center; gap: 2px; font-size: .74em; padding: 1px 7px; border-radius: 9px; background: rgba(127,127,127,.18); color: var(--primary-text-color); white-space: nowrap; font-weight: 500; flex: none; }
.badge ha-icon { --mdc-icon-size: 13px; }
.badge.warn { background: rgba(250,178,25,.3); }
.gratis { font-weight: 500; font-size: .88em; color: var(--secondary-text-color); }
.hinweis { display: flex; align-items: center; gap: 8px; font-size: .85em; border-radius: 8px; padding: 7px 10px; margin: 8px 0 4px; background: rgba(127,127,127,.09); color: var(--primary-text-color); }
.hinweis ha-icon { --mdc-icon-size: 18px; flex: none; }
.hinweis.warn { background: rgba(250,178,25,.16); }
.mix { margin: 10px 2px 2px; }
.balken { display: flex; gap: 2px; height: 8px; }
.balken span { flex-basis: 0; min-width: 3px; border-radius: 4px; }
.s1 { background: var(--fb-s1); }
.s2 { background: var(--fb-s2); }
.s3 { background: var(--fb-s3); }
.s4 { background: var(--fb-s4); }
.legende { display: flex; flex-wrap: wrap; gap: 3px 12px; font-size: .8em; color: var(--secondary-text-color); margin-top: 6px; }
.legende i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 5px; vertical-align: -1px; }
.leiste { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin: 10px 0 2px; }
.liste-info { margin: 10px 2px 2px; }
.knopf { display: inline-flex; align-items: center; gap: 2px; border: 0; border-radius: 18px; padding: 7px 16px 7px 10px; background: var(--primary-color); color: var(--text-primary-color, #fff); font: inherit; cursor: pointer; }
.knopf ha-icon { --mdc-icon-size: 18px; }
.tab-zahl { display: inline-block; min-width: 1.3em; margin-left: 4px; padding: 0 5px; border-radius: 9px; font-size: .78em; line-height: 1.45; font-weight: 600; background: var(--accent-color, #ff9800); color: #fff; box-sizing: border-box; }
.vorschlaege { margin: 10px 0 6px; padding: 8px 8px 4px; border-radius: 12px; background: rgba(255,152,0,.10); border: 1px solid rgba(255,152,0,.35); }
.v-kopf { display: flex; align-items: center; gap: 8px; font-size: .85em; padding: 0 2px 4px; }
.vorschlaege.konto { background: rgba(3,169,244,.08); border-color: rgba(3,169,244,.35); }
.vorschlaege.konto summary { cursor: pointer; list-style: none; }
.vorschlaege.konto summary::-webkit-details-marker { display: none; }
.vorschlaege.konto .v-kopf ha-icon { color: var(--info-color, #039be5); }
.v-kopf ha-icon { --mdc-icon-size: 18px; color: var(--accent-color, #ff9800); flex: none; }
.vz { align-items: center; background: var(--card-background-color, var(--ha-card-background, #fff)); }
.vorschlaege.sprung { cursor: pointer; padding: 8px 8px; }
.vorschlaege.sprung .v-kopf { padding: 0 2px; }
.vorschlaege.sprung:hover, .vorschlaege.sprung:focus-visible { filter: brightness(.97); outline: none; }
.vorschlaege.sprung .v-kopf ha-icon.sprung-pfeil { margin-left: auto; color: var(--secondary-text-color); }
.link-knopf { border: 0; background: none; padding: 4px 2px; font: inherit; font-size: .9em; color: var(--primary-color); cursor: pointer; text-decoration: underline; text-underline-offset: 2px; }
.vz .icon { flex: none; }
.klein { font-size: .84em; color: var(--secondary-text-color); }
.leer { color: var(--secondary-text-color); padding: 20px 8px; text-align: center; line-height: 1.6; }
.block { margin: 14px 0 6px; }
.block h3 { margin: 0 0 6px; font-size: .95em; font-weight: 500; }
table.vgl { width: 100%; border-collapse: collapse; font-size: .9em; }
table.vgl th { text-align: right; font-weight: 500; color: var(--secondary-text-color); font-size: .88em; padding: 2px 4px 4px; }
table.vgl th:first-child { text-align: left; }
table.vgl td { padding: 6px 4px; border-top: 1px solid var(--divider-color); text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
table.vgl td:first-child { text-align: left; color: var(--secondary-text-color); white-space: normal; }
.fazit { display: flex; gap: 8px; align-items: flex-start; margin: 10px 0 0; font-size: .9em; line-height: 1.45; background: rgba(127,127,127,.08); border-radius: 8px; padding: 8px 10px; }
.fazit ha-icon { --mdc-icon-size: 18px; flex: none; color: var(--secondary-text-color); }
.notiz { margin: 6px 2px 0; line-height: 1.4; }
.mz { display: flex; flex-direction: column; gap: 1px; padding: 6px 2px; border-top: 1px solid var(--divider-color); font-size: .86em; color: var(--secondary-text-color); }
.mz .mn { color: var(--primary-text-color); font-weight: 500; }
.o1 { background: var(--fb-s3); }
.o2 { background: var(--fb-s2); }
.o3 { background: var(--fb-s4); }
.k1 { background: var(--fb-k1); }
.k2 { background: var(--fb-k2); }
.k3 { background: var(--fb-k3); }
.aw-filter { display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0 2px; }
.seg { display: inline-flex; border: 1px solid var(--divider-color); border-radius: 16px; overflow: hidden; flex: none; }
.seg button { border: 0; background: none; color: var(--primary-text-color); padding: 5px 12px; font: inherit; font-size: .86em; cursor: pointer; }
.seg button + button { border-left: 1px solid var(--divider-color); }
.seg button.an { background: var(--primary-color); color: var(--text-primary-color, #fff); }
.aw-kopf { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin: 16px 0 2px; }
.aw-kopf h3 { margin: 0; font-size: .95em; font-weight: 500; }
.st { margin: 8px 0 2px; }
.st-z { display: grid; grid-template-columns: 12px minmax(0, 1fr) auto; column-gap: 8px; row-gap: 1px; padding: 6px 2px; border-top: 1px solid var(--divider-color); align-items: baseline; }
.st-z i { width: 10px; height: 10px; border-radius: 3px; align-self: center; }
.st-n { font-weight: 500; min-width: 0; }
.st-w { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.st-p { display: inline-block; min-width: 3.2em; color: var(--secondary-text-color); font-size: .9em; }
.st-z small { grid-column: 2; color: var(--secondary-text-color); font-size: .8em; line-height: 1.35; }
.st-z small.r { grid-column: 3; text-align: right; white-space: nowrap; }
.st-z.ges .st-n { font-weight: 600; }
.sc { display: grid; grid-template-columns: auto minmax(0, 1fr); grid-template-rows: 150px auto; column-gap: 6px; margin: 10px 0 6px; }
.sc-y { position: relative; min-width: 2em; font-size: .72em; color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
.sc-y span { position: absolute; right: 0; transform: translateY(50%); line-height: 1; white-space: nowrap; }
.sc-p { position: relative; }
.sc-g i { position: absolute; left: 0; right: 0; height: 1px; background: var(--fb-gitter); }
.sc-g i:first-child { background: var(--fb-achse); }
.sc-c { position: absolute; inset: 0; display: flex; }
.sp { flex: 1 1 0; min-width: 0; display: flex; align-items: flex-end; justify-content: center; outline: none; cursor: pointer; }
.sp[aria-hidden] { cursor: default; }
.sp:focus-visible { box-shadow: inset 0 0 0 2px var(--primary-color); border-radius: 4px; }
.sb { width: min(24px, 64%); display: flex; flex-direction: column-reverse; gap: 2px; }
.sb span { flex-basis: 0; min-height: 2px; }
.sb span:last-child { border-radius: 4px 4px 0 0; }
.sp.hv .sb { filter: brightness(1.12); }
.sc-x { grid-column: 2; display: flex; margin-top: 4px; font-size: .72em; color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
.sc-x span { flex: 1 1 0; min-width: 0; text-align: center; white-space: nowrap; overflow: visible; }
.sc-tip { position: absolute; z-index: 3; pointer-events: none; background: var(--card-background-color, var(--ha-card-background, #fff)); color: var(--primary-text-color); border: 1px solid var(--divider-color); border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,.2); padding: 6px 9px; font-size: .8em; white-space: nowrap; }
.sc-tip[hidden] { display: none; }
:is(.sc-tip, .pebs-mk-inhalt) .tk { color: var(--secondary-text-color); margin-bottom: 3px; }
:is(.sc-tip, .pebs-mk-inhalt) .tz { display: flex; align-items: center; gap: 6px; line-height: 1.55; }
:is(.sc-tip, .pebs-mk-inhalt) .tz i { width: 12px; height: 3px; border-radius: 2px; flex: none; }
:is(.sc-tip, .pebs-mk-inhalt) .tz b { font-weight: 600; min-width: 4.8em; text-align: right; font-variant-numeric: tabular-nums; }
:is(.sc-tip, .pebs-mk-inhalt) .tz span { color: var(--secondary-text-color); }
:is(.sc-tip, .pebs-mk-inhalt) .ts { margin-top: 3px; padding-top: 3px; border-top: 1px solid var(--divider-color); color: var(--secondary-text-color); }
table.sum { width: 100%; border-collapse: collapse; font-size: .84em; margin: 12px 0 4px; }
table.sum caption { caption-side: top; text-align: left; color: var(--secondary-text-color); font-size: .9em; padding: 0 2px 4px; }
table.sum th { font-weight: 500; color: var(--secondary-text-color); font-size: .9em; text-align: right; padding: 2px 3px 4px; vertical-align: bottom; }
table.sum th:first-child, table.sum td:first-child { text-align: left; }
table.sum th i { display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 3px; }
table.sum td { padding: 5px 3px; border-top: 1px solid var(--divider-color); text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; vertical-align: top; }
table.sum td:first-child { white-space: normal; }
table.sum td small { display: block; color: var(--secondary-text-color); font-size: .86em; margin-top: 1px; }
table.sum tr.ges td { font-weight: 600; }
table.sum td.nix { color: var(--secondary-text-color); }
ha-icon { --mdc-icon-size: 20px; }
details.pebs-hilfe { border: 1px dashed var(--divider-color); border-radius: 10px; padding: 6px 10px; margin: 8px 0; }
details.pebs-hilfe > summary { cursor: pointer; list-style: none; display: flex; gap: 6px; align-items: center; color: var(--primary-color); font-size: .9em; font-weight: 500; }
details.pebs-hilfe > summary::-webkit-details-marker { display: none; }
details.pebs-hilfe > summary ha-icon { --mdc-icon-size: 18px; flex: none; }
details.pebs-hilfe .pebs-hilfe-pfeil { margin-left: auto; transition: transform .2s; }
details.pebs-hilfe[open] .pebs-hilfe-pfeil { transform: rotate(180deg); }
.pebs-hilfe-text { font-size: .88em; line-height: 1.45; padding-top: 6px; color: var(--primary-text-color); }
.pebs-hilfe-text ul { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 5px; }
.pebs-hilfe-text p { margin: 6px 0 0; }
.pebs-hilfe-text b { font-weight: 500; }
`;

const DIALOG_CSS_ROH = `
.hg { position: fixed; inset: 0; background: rgba(0,0,0,.5); z-index: 10000; display: flex; align-items: flex-end; justify-content: center; }
@media (min-width: 600px) { .hg { align-items: center; } }
.box { background: var(--card-background-color, var(--ha-card-background, #fff)); color: var(--primary-text-color, #212121); width: 100%; max-width: 560px; max-height: 92vh; overflow: auto; border-radius: 16px 16px 0 0; box-shadow: 0 8px 30px rgba(0,0,0,.35); font-family: var(--ha-font-family-body, Roboto, Noto, sans-serif); font-size: 15px; -webkit-overflow-scrolling: touch; }
@media (min-width: 600px) { .box { border-radius: 16px; } }
.kopf { position: sticky; top: 0; background: var(--card-background-color, var(--ha-card-background, #fff)); display: flex; align-items: center; padding: 14px 12px 6px 16px; gap: 8px; z-index: 2; }
.kopf h2 { margin: 0; font-size: 1.12em; font-weight: 500; flex: 1; }
.inhalt { padding: 0 16px 10px; }
.zeile { display: flex; align-items: center; gap: 8px; margin: 10px 0; flex-wrap: wrap; }
.zeile > label { min-width: 6.4em; color: var(--secondary-text-color); font-size: .9em; }
.zeile.ort { margin: 6px 0; }
input { font: inherit; font-size: 16px; color: var(--primary-text-color); background: var(--input-fill-color, rgba(127,127,127,.1)); border: 1px solid var(--divider-color, rgba(127,127,127,.3)); border-radius: 8px; padding: 7px 9px; min-width: 0; }
input[type=checkbox] { width: 20px; height: 20px; padding: 0; accent-color: var(--primary-color); flex: none; }
input::placeholder { color: var(--secondary-text-color); opacity: .75; }
.voll { flex: 1; }
.schmal { width: 5.5em; }
.mittel { width: 9em; }
.neben { color: var(--secondary-text-color); font-size: .8em; flex-basis: 100%; margin: -4px 0 0 calc(6.4em + 8px); line-height: 1.35; }
.neben2 { color: var(--secondary-text-color); font-size: .8em; flex-basis: 100%; line-height: 1.35; }
.schalter { display: flex; align-items: center; gap: 10px; margin: 12px 0; cursor: pointer; flex-wrap: wrap; }
.schalter small { color: var(--secondary-text-color); font-size: .8em; flex-basis: 100%; margin-left: 30px; margin-top: -6px; line-height: 1.35; }
.chips { display: flex; gap: 4px; flex-wrap: wrap; align-items: center; }
.frei { flex: 1; min-width: 7em; }
.chips button { padding: 6px 12px; border-radius: 16px; border: 1px solid var(--divider-color, rgba(127,127,127,.3)); background: none; color: var(--primary-text-color); font: inherit; cursor: pointer; }
.chips button.an { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
.abschnitt { margin: 16px 0 2px; font-weight: 500; font-size: .9em; color: var(--primary-color); border-top: 1px solid var(--divider-color, rgba(127,127,127,.3)); padding-top: 12px; }
.wert { display: flex; gap: 10px; padding: 7px 0; border-bottom: 1px solid var(--divider-color, rgba(127,127,127,.18)); }
.wl { width: 7.6em; flex: none; color: var(--secondary-text-color); font-size: .9em; padding-top: 1px; }
.ww { flex: 1; min-width: 0; }
.ww small { display: block; color: var(--secondary-text-color); font-size: .82em; margin-top: 1px; }
.warnt { display: inline-flex; align-items: center; gap: 4px; font-weight: 500; }
.warnt ha-icon { --mdc-icon-size: 18px; color: #fab219; }
.info { display: flex; align-items: center; gap: 8px; font-size: .9em; color: var(--primary-text-color); background: rgba(127,127,127,.09); border-radius: 8px; padding: 8px 10px; margin: 8px 0; line-height: 1.4; }
.info small { color: var(--secondary-text-color); }
.info.klein { font-size: .84em; color: var(--secondary-text-color); }
.info ha-icon { --mdc-icon-size: 18px; flex: none; color: var(--secondary-text-color); }
.rechnung { min-height: 1.2em; margin: -4px 0 0 calc(6.4em + 8px); color: var(--secondary-text-color); font-size: .9em; }
.frage { display: flex; gap: 8px; align-items: flex-start; background: rgba(250,178,25,.18); border-radius: 8px; padding: 10px; margin: 10px 0; font-size: .92em; line-height: 1.4; }
.frage ha-icon { --mdc-icon-size: 20px; color: #fab219; flex: none; }
.klein { font-size: .85em; color: var(--secondary-text-color); }
.erkl { margin: 2px 0 6px; line-height: 1.4; }
.fehler { color: var(--error-color, #db4437); font-size: .9em; margin: 10px 0; }
.fuss { position: sticky; bottom: 0; background: var(--card-background-color, var(--ha-card-background, #fff)); display: flex; gap: 8px; padding: 10px 16px 14px; border-top: 1px solid var(--divider-color, rgba(127,127,127,.3)); align-items: center; flex-wrap: wrap; }
.spacer { flex: 1; }
.btn { display: inline-flex; align-items: center; gap: 6px; border: 0; border-radius: 18px; padding: 8px 16px; font: inherit; cursor: pointer; background: rgba(127,127,127,.15); color: var(--primary-text-color); }
.btn ha-icon { --mdc-icon-size: 18px; }
.btn.haupt { background: var(--primary-color); color: var(--text-primary-color, #fff); }
.btn.rot { color: var(--error-color, #db4437); background: none; padding-left: 8px; padding-right: 8px; }
.btn.rot-voll { background: var(--error-color, #db4437); color: #fff; }
.btn[disabled], .icon[disabled] { opacity: .5; cursor: default; }
.icon { border: 0; background: none; color: var(--secondary-text-color); padding: 6px; border-radius: 50%; cursor: pointer; display: inline-flex; }
p { margin: 8px 0; line-height: 1.45; }
a.btn { text-decoration: none; }
.btn.klein { padding: 6px 12px; font-size: .92em; }
.beleg { margin: 6px 0 12px; padding-bottom: 12px; border-bottom: 1px solid var(--divider-color, rgba(127,127,127,.3)); }
.beleg-knoepfe { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin: 2px 0 4px; }
.beleg-zeile + .beleg-knoepfe { margin-top: 8px; }
.btn.datei { position: relative; overflow: hidden; }
.btn.datei input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; font-size: 0; padding: 0; border: 0; margin: 0; }
.btn.datei.aus { opacity: .5; }
.beleg-erkl { display: block; color: var(--secondary-text-color); font-size: .8em; line-height: 1.35; margin-top: 2px; }
.beleg-zeile { display: flex; gap: 10px; align-items: flex-start; }
.pebs-zb { overflow: auto; max-width: 100%; max-height: 75vh; touch-action: pan-x pan-y; -webkit-overflow-scrolling: touch; }
.beleg-zeile.gross { flex-direction: column; } .beleg-zeile.gross .pebs-zb { width: 100%; }
.beleg-bild { width: 64px; height: 84px; object-fit: cover; border-radius: 6px; border: 1px solid var(--divider-color, rgba(127,127,127,.3)); flex: none; cursor: zoom-in; background: rgba(127,127,127,.09); display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px; color: var(--secondary-text-color); font-size: .8em; text-decoration: none; box-sizing: border-box; }
.beleg-bild ha-icon { --mdc-icon-size: 26px; }
.beleg-zeile.gross .beleg-bild { width: 100%; height: auto; object-fit: contain; cursor: zoom-out; }
.beleg-bild.pdf { cursor: pointer; }
.beleg-text { flex: 1; min-width: 0; display: flex; gap: 6px; align-items: flex-start; font-size: .9em; line-height: 1.4; padding-top: 2px; }
.beleg-text ha-icon { --mdc-icon-size: 16px; flex: none; margin-top: 1px; color: var(--secondary-text-color); }
.dreht { animation: dreh 1s linear infinite; }
@keyframes dreh { to { transform: rotate(360deg); } }
`;
const DIALOG_CSS = DIALOG_CSS_ROH;
// Stil der Einstellungen im blauen Bereich über der Karte (ab 1.21.0): dieselben Regeln wie in den Fenstern, aber nur
// innerhalb von .fb-einst – so stören sie die Karte nicht. Regeln für das Fenster selbst (.hg, .box, .kopf, .fuss) fallen weg.
const EINST_CSS = DIALOG_CSS_ROH
  .replace(/@[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}/g, "")
  .replace(/([^{}]+)\{([^{}]*)\}/g, (m, sel, regeln) => {
    const s = sel.split(",").map((x) => x.trim()).filter((x) => x && !/^(\.hg|\.box|\.kopf|\.fuss|\.inhalt|\.abschnitt|\.beleg|\.dreht)/.test(x));
    return s.length ? `${s.map((x) => `.fb-einst ${x}`).join(", ")} {${regeln}}\n` : "";
  }) + `
  .fb-einst { font-size: 14px; }
  #pl .pl-einst #pl-einst-inhalt .fb-einst > h4:first-child { margin-top: 0; }
  #pl .pl-einst #pl-einst-inhalt .fb-einst h4 { color: var(--primary-text-color); }
  .fb-einst .e-fuss { display: flex; gap: 8px; justify-content: flex-end; align-items: center; flex-wrap: wrap; margin: 12px 0 2px; }
`;

// Foto vor dem Hochladen verkleinern (längste Seite höchstens 2400 Pixel, JPEG) – reicht für die Texterkennung, spart
// Zeit im Mobilfunk. Drehung laut Kamera wird dabei eingerechnet. PDFs und andere Dateien bleiben, wie sie sind.
async function bildVerkleinern(datei, max = 2400, qualitaet = 0.85) {
  if (!datei || !/^image\/(jpeg|png|webp)$/i.test(datei.type || "") || typeof createImageBitmap !== "function") return datei;
  let bild;
  try {
    bild = await createImageBitmap(datei, { imageOrientation: "from-image" });
  } catch (err) {
    try {
      bild = await createImageBitmap(datei);
    } catch (err2) {
      return datei;
    }
  }
  const f = Math.min(1, max / Math.max(bild.width, bild.height));
  if (f === 1 && datei.size < 2500000) {
    if (bild.close) bild.close();
    return datei;
  }
  const c = document.createElement("canvas");
  c.width = Math.max(1, Math.round(bild.width * f));
  c.height = Math.max(1, Math.round(bild.height * f));
  c.getContext("2d").drawImage(bild, 0, 0, c.width, c.height);
  if (bild.close) bild.close();
  const blob = await new Promise((ok) => c.toBlob(ok, "image/jpeg", qualitaet));
  return blob ? new File([blob], "tankbeleg.jpg", { type: "image/jpeg" }) : datei;
}

// ---------- Karte ----------

function fehlerText(err) {
  return (err && (err.message || (err.body && err.body.message) || err.code)) || String(err);
}

// ------------------------------------------------------------------ Position halten (gleich in allen peBs-Karten)
// Was man antippt, bleibt beim Neuzeichnen der Karte genau an seiner Stelle auf dem Bildschirm – auch wenn sie kurz
// nachlädt (solange hält die Karte ihre Höhe). Verschwindet es (z. B. ein erledigter Eintrag), rückt das Nächste an
// seine Stelle. Zeichnet die Karte ohne Tippen neu (neue Daten), bleibt stehen, was oben im Bild ist. Rollt man selbst
// (Wischen, Mausrad, Tasten), tippt man außerhalb der Karte oder ändert sich die Größe des Bildes (Tastatur auf dem
// Handy), hält der Baustein nichts mehr fest; Elemente in einem Fenster über der Seite hält er nie. Von selbst rollt
// eine Karte nie mehr ganz nach oben: PebsPosition.zeigen(el) bringt Aufgeklapptes nur so weit ins Bild, dass sein
// Anfang zu sehen ist ({ ganz: true }: das ganze Element, wenn es passt); nur Sprünge aus einer anderen Karte dürfen
// mit { oben: true } an den oberen Rand. Erkannt werden Elemente am Merkmal (data-…, id, name, for, href; sonst Tag und
// Klassen) und ihrer Nummer darunter – so übersteht der Halt das Neuzeichnen (innerHTML).
// „Weitere zeigen“ (Attribut data-pebs-weiter am Knopf, bei Umschaltern nur im zugeklappten Zustand): gehalten wird,
// was über dem Knopf steht, nicht der Knopf oder das Nächste – neue Zeilen wachsen nach unten, die Ansicht bleibt stehen.
// Einbinden: PebsPosition.anbinden(this.shadowRoot) direkt nach attachShadow; mehrfaches Anbinden schadet nicht.
class PebsPosition {
  static anbinden(wurzel) {
    if (!wurzel || typeof MutationObserver === "undefined" || typeof wurzel.addEventListener !== "function") return null;
    let p = PebsPosition.gebunden.get(wurzel);
    if (!p) {
      try {
        p = new PebsPosition(wurzel);
      } catch (_e) {
        return null; // Tests ohne echtes DOM: ohne Halt
      }
      PebsPosition.gebunden.set(wurzel, p);
    }
    return p;
  }

  // Element ins Bild bringen, ohne zu springen: nur wenn sein Anfang nicht zu sehen ist, und nur so weit wie nötig.
  static zeigen(el, { oben = false, ganz = false, glatt = true } = {}) {
    if (!el?.isConnected || typeof el.getBoundingClientRect !== "function") return;
    for (const w of [el.shadowRoot, el.getRootNode?.()]) {
      const p = w && PebsPosition.gebunden.get(w);
      if (!p) continue;
      p.loslassen(); // die Karte will selbst dorthin – nichts mehr festhalten …
      p.frei = Date.now() + 1200; // … auch nicht beim gleich folgenden Neuzeichnen
    }
    const r = el.getBoundingClientRect();
    if (!r.height && !r.width) return;
    const kopf = PebsPosition.kopf(el);
    const hoehe = window.innerHeight || document.documentElement.clientHeight || 0;
    let dy = 0;
    if (oben || r.top < kopf) dy = r.top - kopf - 8;
    else {
      // so viel vom Anfang soll zu sehen sein: ein Drittel des Bildes – mit ganz das ganze Element, wenn es passt
      const passt = ganz && r.height <= hoehe - kopf - 16;
      const anfang = passt ? r.height : Math.min(r.height, Math.max(80, (hoehe - kopf) * 0.33));
      if (r.top + anfang > hoehe) dy = Math.min(r.top + anfang - hoehe + 8, r.top - kopf - 8);
    }
    if (Math.abs(dy) >= 1) PebsPosition.rollen(el, dy, glatt);
  }

  // Unterkante der Kopfleiste von Home Assistant (Titel und Tabs) – darunter beginnt das Sichtbare
  static kopf(start) {
    let n = start;
    for (let i = 0; i < 40 && n; i += 1) {
      const host = n.getRootNode?.()?.host;
      if (!host) break;
      if (host.localName === "hui-root") {
        const r = host.shadowRoot?.querySelector(".header")?.getBoundingClientRect();
        if (r) return r.height > 0 ? Math.max(0, r.bottom) : 0;
        break;
      }
      n = host;
    }
    try {
      const h = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--header-height"));
      return Number.isFinite(h) && h > 0 ? h : 56;
    } catch (_e) {
      return 56;
    }
  }

  // Der Bereich, in dem die Karte rollt (in Home Assistant meist die ganze Seite)
  static rollbar(start) {
    for (let n = start; n;) {
      n = n.assignedSlot || n.parentElement || n.parentNode?.host || null;
      if (!n || n === document.body || n === document.documentElement) break;
      let oy = "";
      try {
        oy = getComputedStyle(n).overflowY;
      } catch (_e) {
        oy = "";
      }
      if (["auto", "scroll", "overlay"].includes(oy) && n.scrollHeight > n.clientHeight + 1) return n;
    }
    return document.scrollingElement || document.documentElement;
  }

  // Rollen; gibt den Bereich zurück und wie weit er sich (sofort) bewegt hat
  static rollen(start, dy, glatt = false) {
    const s = PebsPosition.rollbar(start);
    const vorher = s.scrollTop;
    let ruhig = false;
    try {
      ruhig = matchMedia("(prefers-reduced-motion: reduce)").matches;
    } catch (_e) {
      ruhig = false;
    }
    try {
      s.scrollBy({ top: dy, behavior: glatt && !ruhig ? "smooth" : "instant" });
    } catch (_e) {
      s.scrollTop += dy;
    }
    return { s, bewegt: s.scrollTop - vorher };
  }

  // Merkmal eines Elements, das das Neuzeichnen übersteht (leer: keins)
  static merkmal(el) {
    if (!el || el.nodeType !== 1 || !el.attributes) return "";
    const teile = [];
    for (const a of el.attributes) {
      const stark = (a.name.startsWith("data-") && !a.name.startsWith("data-pebs")) ||
        ["id", "name", "for", "href"].includes(a.name);
      if (stark && a.value.length <= 300) teile.push(`[${a.name}="${window.CSS.escape(a.value)}"]`);
    }
    if (teile.length) return el.localName + teile.join("");
    const klassen = [...(el.classList || [])].filter((k) => !/^(auf|zu|offen|aktiv|an|aus|busy|laeuft|neu|gewaehlt|markiert)$/.test(k));
    return klassen.length ? el.localName + klassen.map((k) => `.${window.CSS.escape(k)}`).join("") : "";
  }

  static global() {
    if (PebsPosition.angemeldet) return;
    PebsPosition.angemeldet = true;
    const nutzer = () => {
      const t = Date.now();
      for (const p of PebsPosition.alle) {
        if (!p.wurzel.host?.isConnected) PebsPosition.alle.delete(p); // kommt beim nächsten Tippen wieder dazu
        p.bewegt = t;
        p.loslassen();
      }
    };
    let startY = null;
    window.addEventListener("wheel", nutzer, { passive: true, capture: true });
    window.addEventListener("touchstart", (ev) => { startY = ev.touches?.[0]?.clientY ?? null; }, { passive: true, capture: true });
    window.addEventListener("touchmove", (ev) => {
      const y = ev.touches?.[0]?.clientY;
      if (startY === null || y === undefined || Math.abs(y - startY) > 10) nutzer(); // kleines Zittern beim Tippen zählt nicht
    }, { passive: true, capture: true });
    window.addEventListener("keydown", (ev) => {
      const t = ev.composedPath?.()[0];
      if (t && (t.isContentEditable || ["input", "textarea", "select"].includes(t.localName))) return;
      if (["PageDown", "PageUp", "ArrowDown", "ArrowUp", "Home", "End", " "].includes(ev.key)) nutzer();
    }, true);
    // Ein Tipp außerhalb einer Karte (auch auf die Bildlaufleiste) beendet ihren Halt
    window.addEventListener("pointerdown", (ev) => {
      const pfad = ev.composedPath?.() || [];
      for (const p of PebsPosition.alle) if (!pfad.includes(p.wurzel)) p.loslassen();
    }, { passive: true, capture: true });
    // Tastatur auf dem Handy, Drehen, anderes Fenster: das Bild ändert sich – der Browser rollt dann selbst
    window.addEventListener("resize", nutzer, { passive: true });
    window.visualViewport?.addEventListener("resize", nutzer, { passive: true });
  }

  constructor(wurzel) {
    this.wurzel = wurzel;
    this.halt = null; // nach dem Tippen: { kette, seit, ende, max, hoehe }
    this.oben = null; // ohne Tippen: was oben im Bild ist
    this.bewegt = 0;
    this.gerollt = 0;
    this.min = null;
    this.box = null;
    this.uhr = null;
    this.bild = 0;
    this.frei = 0; // bis dahin hält der Baustein nichts fest (die Karte rollt selbst, zeigen)
    const merken = (ev) => this.tippen(ev);
    wurzel.addEventListener("pointerdown", merken, true);
    wurzel.addEventListener("click", merken, true);
    wurzel.addEventListener("change", merken, true);
    wurzel.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") merken(ev); }, true);
    PebsPosition.global();
    this.zeichnenAbfangen();
    this.beob = new MutationObserver(() => this.neu());
    this.beob.observe(wurzel, { childList: true, subtree: true });
  }

  // Zeichnet die Karte alles neu (wurzel.innerHTML = …), ist die neue ha-card einen Moment lang leer. Der Browser
  // rollte dann ganz nach oben. Deshalb vorher die Höhe festhalten; neu() gibt sie wieder frei.
  zeichnenAbfangen() {
    const art = typeof ShadowRoot === "undefined" ? null : Object.getOwnPropertyDescriptor(ShadowRoot.prototype, "innerHTML")
      || Object.getOwnPropertyDescriptor(window.Element?.prototype || {}, "innerHTML");
    if (!art?.set || !(this.wurzel instanceof ShadowRoot)) return;
    const p = this;
    Object.defineProperty(this.wurzel, "innerHTML", {
      configurable: true,
      get() { return art.get.call(this); },
      set(html) {
        const host = this.host;
        if (!p.min && host?.isConnected && host.style) {
          const h = host.getBoundingClientRect().height;
          if (h && PebsPosition.rollbar(host).scrollTop >= 1) {
            p.min = { alt: host.style.minHeight };
            host.style.minHeight = `${Math.round(h)}px`;
          }
        }
        art.set.call(this, html);
      },
    });
  }

  // Die neue ha-card, solange sie ihren Inhalt noch nicht zeigt (Lit zeichnet erst im nächsten Schritt)
  unfertig() {
    const k = this.wurzel.querySelector("ha-card");
    return k?.shadowRoot && !k.shadowRoot.querySelector("slot") ? k : null;
  }

  tippen(ev) {
    const jetzt = Date.now();
    if (ev.type !== "pointerdown" && this.halt && jetzt - this.halt.seit < 800) return; // schon gemerkt
    const host = this.wurzel.host;
    if (!host?.isConnected) return;
    const pfad = ev.composedPath?.() || [];
    const ziel = pfad.find((n) => n?.nodeType === 1 && n.getRootNode?.() === this.wurzel);
    const kette = [];
    for (let el = ziel; el && kette.length < 8; el = el.parentElement) {
      const k = this.eintrag(el);
      if (k) kette.push(k);
    }
    // Eindeutige Merkmale (data-…, id) zuerst: Klassen allein treffen nach dem Aufklappen leicht die nächste Zeile
    kette.sort((a, b) => b.sel.includes("[") - a.sel.includes("["));
    const oben = this.obenFinden();
    if (oben) kette.push(oben); // zur Not: was oben im Bild ist
    const weiter = pfad.find((n) => n?.nodeType === 1 && n.hasAttribute?.("data-pebs-weiter"));
    const fest = weiter ? this.darueber(weiter) : null;
    if (fest) kette.splice(0, kette.length, fest);
    if (!kette.length) return;
    PebsPosition.alle.add(this);
    this.anschliessen();
    this.mindestEnde();
    this.halt = { kette, seit: jetzt, ende: jetzt + PebsPosition.FENSTER, max: jetzt + PebsPosition.MAX,
      hoehe: host.getBoundingClientRect().height || 0 };
    this.wecker();
  }

  // Was über einem Knopf „Weitere zeigen“ steht (am Knopf hochsteigen, bis davor etwas mit Merkmal kommt)
  darueber(knopf) {
    for (let n = knopf; n && n.getRootNode?.() === this.wurzel; n = n.parentElement) {
      const oben = n.getBoundingClientRect().top;
      for (let v = n.previousElementSibling; v; v = v.previousElementSibling) {
        const k = v.getBoundingClientRect().bottom <= oben + 1 ? this.eintrag(v) : null;
        if (k) return { ...k, danach: null, davor: null };
      }
    }
    return null;
  }

  eintrag(el) {
    const sel = PebsPosition.merkmal(el);
    if (!sel) return null;
    const r = el.getBoundingClientRect();
    if (!r.height && !r.width) return null;
    return { sel, nr: this.nummer(el, sel), top: r.top, danach: this.nachbar(el, "nextElementSibling"),
      davor: this.nachbar(el, "previousElementSibling") };
  }

  nachbar(el, richtung) {
    let n = el[richtung];
    for (let i = 0; n && i < 6; i += 1, n = n[richtung]) {
      const sel = PebsPosition.merkmal(n);
      const r = n.getBoundingClientRect();
      if (sel && (r.height || r.width)) return { sel, nr: this.nummer(n, sel), top: r.top };
    }
    return null;
  }

  nummer(el, sel) {
    try {
      return Math.max(0, [...this.wurzel.querySelectorAll(sel)].indexOf(el));
    } catch (_e) {
      return 0;
    }
  }

  finden(sel, nr) {
    try {
      return this.wurzel.querySelectorAll(sel)[nr] || null;
    } catch (_e) {
      return null;
    }
  }

  // Nach dem Neuzeichnen (MutationObserver – noch vor dem nächsten Bild)
  neu(versuch = 0) {
    const jetzt = Date.now();
    if (this.halt && jetzt > this.halt.ende) this.loslassen(false);
    const host = this.wurzel.host;
    if (!host?.isConnected) {
      this.mindestEnde();
      return;
    }
    const karte = versuch < 5 ? this.unfertig() : null;
    if (karte) { // erst messen, wenn die ha-card fertig ist – noch vor dem nächsten Bild, notfalls im nächsten
      const weiter = () => this.neu(versuch + 1);
      if (versuch < 4) Promise.resolve(karte.updateComplete).then(weiter, weiter);
      else requestAnimationFrame(weiter);
      return;
    }
    PebsPosition.alle.add(this);
    this.anschliessen(); // ab jetzt merkt sich der Baustein beim Rollen, was oben im Bild ist
    if (jetzt < this.frei) {
      // die Karte rollt gerade selbst (zeigen) – nichts festhalten
    } else if (this.halt) {
      this.halt.ende = Math.min(this.halt.max, Math.max(this.halt.ende, jetzt + PebsPosition.NACHLAUF));
      this.mindestHalten(); // erst die Höhe halten, dann messen – sonst rollt der Browser schon nach oben
      if (this.halten(this.halt.kette, true)) this.mindestEnde();
      this.wecker();
    } else if (this.oben && jetzt - this.bewegt > 400 && jetzt - this.gerollt > 200) {
      this.halten([this.oben], false); // nicht, während die Seite noch rollt (Schwung nach dem Wischen)
    }
    if (!this.halt) this.mindestEnde();
    this.oben = this.obenFinden();
  }

  halten(kette, tipp) {
    for (const k of kette) {
      let el = this.finden(k.sel, k.nr);
      let soll = k.top;
      if (!el && k.danach) el = this.finden(k.danach.sel, k.danach.nr); // das Nächste rückt an die Stelle
      if (!el && k.davor) {
        el = this.finden(k.davor.sel, k.davor.nr);
        soll = k.davor.top;
      }
      if (!el) continue;
      const r = el.getBoundingClientRect();
      if (!r.height && !r.width) continue;
      const dy = r.top - soll;
      if (Math.abs(dy) < 1) return true;
      const { s, bewegt } = PebsPosition.rollen(this.wurzel.host, dy, false);
      if (Math.abs(bewegt) >= 1 && Math.abs(el.getBoundingClientRect().top - r.top) < 0.5) {
        // bleibt beim Rollen stehen (z. B. in einem Fenster über der Seite): zurück, das Nächste versuchen
        try {
          s.scrollBy({ top: -bewegt, behavior: "instant" });
        } catch (_e) {
          s.scrollTop -= bewegt;
        }
        continue;
      }
      return true;
    }
    return !tipp;
  }

  // Was oben im Bild ist (nur wenn die Karte oben aus dem Bild ragt)
  obenFinden() {
    const host = this.wurzel.host;
    if (!host?.isConnected || typeof this.wurzel.elementFromPoint !== "function") return null;
    const kopf = PebsPosition.kopf(host);
    const h = host.getBoundingClientRect();
    if (h.top >= kopf || h.bottom <= kopf + 20) return null;
    const x = Math.min(Math.max(h.left + h.width / 2, 1), (window.innerWidth || 1) - 1);
    let el = this.wurzel.elementFromPoint(x, kopf + 12);
    for (; el && el.getRootNode?.() === this.wurzel; el = el.parentElement) {
      const k = this.eintrag(el);
      if (k) return k;
    }
    return null;
  }

  anschliessen() {
    const s = PebsPosition.rollbar(this.wurzel.host);
    if (s === this.box) return;
    const auf = s === document.scrollingElement || s === document.documentElement ? window : s;
    if (this.box) (this.box === document.scrollingElement || this.box === document.documentElement ? window : this.box)
      .removeEventListener("scroll", this.beimRollen);
    this.beimRollen = this.beimRollen || (() => {
      this.gerollt = Date.now();
      if (this.bild) return;
      this.bild = requestAnimationFrame(() => {
        this.bild = 0;
        if (!this.halt) this.oben = this.obenFinden();
      });
    });
    auf.addEventListener("scroll", this.beimRollen, { passive: true });
    this.box = s;
  }

  mindestHalten() {
    const host = this.wurzel.host;
    if (this.min || !host?.style || !this.halt?.hoehe) return;
    this.min = { alt: host.style.minHeight };
    host.style.minHeight = `${Math.round(this.halt.hoehe)}px`;
  }

  mindestEnde() {
    const host = this.wurzel.host;
    if (!this.min) return;
    if (host?.style) host.style.minHeight = this.min.alt;
    this.min = null;
  }

  wecker() {
    clearTimeout(this.uhr);
    const h = this.halt;
    if (!h) return;
    this.uhr = setTimeout(() => {
      if (this.halt === h && Date.now() >= h.ende) this.loslassen();
      else if (this.halt === h) this.wecker();
    }, Math.max(50, h.ende - Date.now() + 20));
  }

  loslassen(freigeben = true) {
    this.halt = null;
    clearTimeout(this.uhr);
    if (freigeben) this.mindestEnde();
  }
}
PebsPosition.gebunden = new WeakMap();
PebsPosition.alle = new Set();
PebsPosition.angemeldet = false;
PebsPosition.FENSTER = 2500; // so lange nach dem Tippen hält der Baustein fest …
PebsPosition.NACHLAUF = 1500; // … und nach jedem Neuzeichnen noch so lange (die Antwort des Diensts kommt später) …
PebsPosition.MAX = 10000; // … höchstens aber so lange

// ------------------------------------------------------------------ Rückmeldung beim Speichern (gleich in allen peBs-Karten)
// Der gedrückte Knopf blinkt „Wird gespeichert …“, danach steht dort „✓ Gespeichert“ oder „✗ Nicht gespeichert“ mit dem
// Grund darunter. Der Zustand hängt am Merkmal des Knopfs (Aktion, Formular, Kennung, Beschriftung) und übersteht so
// das Neuzeichnen der Karte. arbeit() meldet: false = nicht gespeichert, Text = nicht gespeichert mit Grund,
// Fehler werfen = nicht gespeichert mit Fehlertext, null = abgebrochen bzw. Rückfrage (keine Anzeige),
// alles andere = gespeichert.
class PebsSpeichern {
  constructor(wurzel) {
    this.wurzel = wurzel;
    this.stand = null;
    this.geaendert = new Set();
    try {
      const blatt = new CSSStyleSheet();
      blatt.replaceSync(PebsSpeichern.STIL);
      wurzel.adoptedStyleSheets = [...wurzel.adoptedStyleSheets, blatt];
    } catch (e) {
      /* ohne eigenen Stil: nur der Text am Knopf wechselt */
    }
    this.beobachter = typeof MutationObserver === "undefined" ? null : new MutationObserver(() => this.anwenden());
  }

  static merkmal(knopf) {
    const attr = (el) => [...el.attributes]
      .filter((a) => /^(data-|id$|name$|value$|type$)/.test(a.name))
      .map((a) => `${a.name}=${a.value}`).join(",");
    const teile = [`${knopf.tagName}[${attr(knopf)}]`];
    const form = knopf.closest("form");
    if (form) {
      teile.push(`form[${attr(form)}]`);
      form.querySelectorAll('input[type="hidden"]').forEach((i) => teile.push(`${i.name}=${i.value}`));
    }
    for (let el = knopf.parentElement; el; el = el.parentElement) {
      const d = el.dataset || {};
      if (el !== form && (d.id || d.key || d.uid)) {
        teile.push(`${el.tagName}[${d.id || ""},${d.key || ""},${d.uid || ""}]`);
        break;
      }
    }
    teile.push(knopf._pebsSp ? knopf._pebsSp.text : (knopf.textContent || "").trim());
    return teile.join("|");
  }

  // arbeit ausführen und den Stand am Knopf zeigen; texte: {laeuft, ok, fehler} ersetzt die Standardtexte
  async speichern(knopf, arbeit, texte = {}) {
    if (!knopf || !knopf.isConnected) return arbeit();
    const merkmal = PebsSpeichern.merkmal(knopf);
    if (this.stand && this.stand.merkmal === merkmal && this.stand.phase === "laeuft") return undefined; // läuft schon
    this.beenden();
    const s = {
      merkmal, phase: "laeuft", grund: "",
      texte: { laeuft: "Wird gespeichert …", ok: "✓ Gespeichert", fehler: "✗ Nicht gespeichert", ...texte },
    };
    this.stand = s;
    this.anwenden();
    const beginn = Date.now();
    let ergebnis;
    let grund = "";
    try {
      ergebnis = await arbeit();
    } catch (e) {
      ergebnis = false;
      grund = String(e?.message || e || "");
    }
    if (ergebnis === null && !grund) {
      if (this.stand === s) this.beenden();
      return null;
    }
    if (typeof ergebnis === "string") grund = ergebnis;
    const ok = ergebnis !== false && typeof ergebnis !== "string" && !grund;
    const rest = 450 - (Date.now() - beginn); // „Wird gespeichert …“ kurz sichtbar lassen
    if (rest > 0) await new Promise((fertig) => setTimeout(fertig, rest));
    if (this.stand !== s) return ergebnis;
    s.phase = ok ? "ok" : "fehler";
    s.grund = ok ? "" : grund;
    this.anwenden();
    clearTimeout(this.uhr);
    this.uhr = setTimeout(() => {
      if (this.stand === s) this.beenden();
    }, ok ? 2500 : 6000);
    return ergebnis;
  }

  anwenden() {
    const s = this.stand;
    if (!s || !this.wurzel) return;
    this.beobachter?.disconnect();
    try {
      for (const k of this.wurzel.querySelectorAll("button")) {
        const merk = k._pebsSp ? k._pebsSp.merkmal : PebsSpeichern.merkmal(k);
        if (merk === s.merkmal) this.zeigen(k, s);
      }
    } finally {
      this.beobachter?.observe(this.wurzel, { childList: true, subtree: true });
    }
  }

  zeigen(k, s) {
    if (!k._pebsSp) {
      k._pebsSp = { merkmal: s.merkmal, html: k.innerHTML, text: (k.textContent || "").trim(), phase: "" };
      this.geaendert.add(k);
    }
    if (k._pebsSp.phase === s.phase) return;
    k._pebsSp.phase = s.phase;
    k.classList.remove("pebs-sp-laeuft", "pebs-sp-ok", "pebs-sp-fehler");
    k.classList.add(`pebs-sp-${s.phase}`);
    k.textContent = s.texte[s.phase];
    if (s.phase === "laeuft") k.setAttribute("aria-busy", "true");
    else k.removeAttribute("aria-busy");
    // Liegt der Knopf nach dem Neuzeichnen in einem zugeklappten Bereich, steht der Stand an dessen Überschrift
    let zu = null;
    for (let el = k.parentElement; el && el !== this.wurzel; el = el.parentElement) {
      if (el.tagName === "DETAILS" && !el.open) zu = el;
    }
    const ueberschrift = zu && zu.querySelector(":scope > summary");
    k._pebsSpMarke?.remove();
    k._pebsSpMarke = null;
    if (ueberschrift) {
      const m = document.createElement("span");
      m.className = `pebs-sp-marke pebs-sp-${s.phase}`;
      m.textContent = s.texte[s.phase];
      ueberschrift.appendChild(m);
      k._pebsSpMarke = m;
    }
    k._pebsSpGrund?.remove();
    if (s.phase === "fehler" && s.grund) {
      const g = document.createElement("span");
      g.className = "pebs-sp-grund";
      g.setAttribute("role", "alert");
      g.textContent = s.grund;
      if (k.parentElement) k.parentElement.appendChild(g); // unter die Knopfreihe, nicht zwischen die Knöpfe
      else k.insertAdjacentElement("afterend", g);
      k._pebsSpGrund = g;
    }
  }

  beenden() {
    clearTimeout(this.uhr);
    this.stand = null;
    this.beobachter?.disconnect();
    for (const k of this.geaendert) {
      k._pebsSpGrund?.remove();
      k._pebsSpMarke?.remove();
      if (k.isConnected && k._pebsSp) {
        k.innerHTML = k._pebsSp.html;
        k.classList.remove("pebs-sp-laeuft", "pebs-sp-ok", "pebs-sp-fehler");
        k.removeAttribute("aria-busy");
      }
      delete k._pebsSp;
      delete k._pebsSpGrund;
      delete k._pebsSpMarke;
    }
    this.geaendert.clear();
  }
}
PebsSpeichern.STIL = `
  .pebs-sp-laeuft { pointer-events:none; cursor:progress; animation:pebs-sp-blinken .9s ease-in-out infinite; }
  .pebs-sp-ok { background:var(--success-color, #43a047) !important; border-color:var(--success-color, #43a047) !important; color:#fff !important; }
  .pebs-sp-fehler { background:var(--error-color, #db4437) !important; border-color:var(--error-color, #db4437) !important; color:#fff !important; }
  .pebs-sp-marke { display:inline-block; margin-left:8px; padding:1px 8px; border-radius:10px; font-size:.78rem; font-weight:600; vertical-align:middle; }
  .pebs-sp-grund { display:block; flex-basis:100%; margin-top:4px; color:var(--error-color, #db4437); font-size:.8rem; line-height:1.3; }
  @keyframes pebs-sp-blinken { 50% { opacity:.35; } }
  @media (prefers-reduced-motion: reduce) { .pebs-sp-laeuft { animation:none; opacity:.6; } }
`;

if (typeof HTMLElement !== "undefined" && typeof customElements !== "undefined" && !customElements.get("fahrtenbuch-karte")) {
  // ------------------------------------------------------------------ Auf- und Zuklappen (gleich in allen peBs-Karten)
  // Jeder aufklappbare Bereich (<details>) zeigt rechts in seiner Überschrift einen Doppelpfeil als Markierung: nach unten =
  // lässt sich aufklappen, nach oben = ist offen. Die ganze Zeile der Überschrift reagiert auf Tipp und Klick, ein Tipp auf
  // eine offene Überschrift klappt den Bereich wieder zu. Ist ein Bereich offen, steht an seinem Ende die Zeile „Zuklappen“
  // mit Doppelpfeil nach oben – auch sie reagiert auf ganzer Breite. Danach rollt die Überschrift wieder ins Bild, falls sie
  // nach oben hinausgeschoben war. Am Aufbau der Karte ändert sich nichts: Pfeil und Zeile unten sind reine Gestaltung
  // (::after), der Tipp auf die Zeile unten wird an der Wurzel abgefangen; die Karte erfährt das Zuklappen wie gewohnt über
  // „toggle“. Ausnehmen: <details data-pebs-klapp="aus"> (z. B. Menüs, die nur wie ein Aufklapp-Bereich gebaut sind).
  // Einbinden: PebsKlappen.anbinden(shadowRoot) – auch für Fenster mit eigener Wurzel; mehrfaches Anbinden schadet nicht.
  class PebsKlappen {
    static anbinden(wurzel) {
      if (!wurzel) return null;
      let k = PebsKlappen.gebunden.get(wurzel);
      if (!k) {
        k = new PebsKlappen(wurzel);
        PebsKlappen.gebunden.set(wurzel, k);
      }
      return k;
    }

    constructor(wurzel) {
      this.wurzel = wurzel;
      try {
        const blatt = new CSSStyleSheet();
        blatt.replaceSync(PebsKlappen.stil());
        wurzel.adoptedStyleSheets = [...(wurzel.adoptedStyleSheets || []), blatt];
      } catch (e) {
        return; // ältere Browser oder Tests ohne echtes DOM: ohne Pfeil und ohne Zeile unten
      }
      if (typeof wurzel.addEventListener !== "function") return;
      wurzel.addEventListener("click", (e) => this.klick(e));
    }

    // Ein Klick, der den Bereich selbst trifft (nicht seinen Inhalt), und zwar in der Zeile ganz unten
    klick(e) {
      const d = e.target;
      if (!d || d.localName !== "details" || !d.open || d.getAttribute("data-pebs-klapp") === "aus") return;
      if (!PebsKlappen.inZeileUnten(d, e.clientY)) return;
      e.preventDefault();
      d.open = false;
      const kopf = d.querySelector(":scope > summary") || d;
      const zeigen = () => {
        const r = kopf.getBoundingClientRect();
        const hoehe = window.innerHeight || document.documentElement.clientHeight;
        if (r.top < 64 || r.bottom > hoehe) kopf.scrollIntoView({ block: "center", behavior: "auto" });
      };
      if (typeof requestAnimationFrame === "function") requestAnimationFrame(zeigen);
      else zeigen();
    }

    static inZeileUnten(d, y) {
      const r = d.getBoundingClientRect();
      let hoehe = 40, rand = 0;
      try {
        const zeile = getComputedStyle(d, "::after"), eigen = getComputedStyle(d);
        const px = (v) => parseFloat(v) || 0;
        hoehe = (px(zeile.height) || 20) + px(zeile.paddingTop) + px(zeile.paddingBottom) + px(zeile.borderTopWidth);
        rand = px(eigen.paddingBottom) + px(eigen.borderBottomWidth);
      } catch (e) {
        /* dann mit den üblichen Maßen */
      }
      return y >= r.bottom - rand - hoehe - 1 && y <= r.bottom;
    }

    static pfeil(pfad) {
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#8a8a8a" d="${pfad}"/></svg>`;
      return `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;
    }

    static stil() {
      const K = `details:not([data-pebs-klapp="aus"])`;
      const runter = PebsKlappen.pfeil("M16.59,5.59L18,7L12,13L6,7L7.41,5.59L12,10.17L16.59,5.59M16.59,11.59L18,13L12,19L6,13L7.41,11.59L12,16.17L16.59,11.59Z");
      const hoch = PebsKlappen.pfeil("M7.41,18.41L6,17L12,11L18,17L16.59,18.41L12,13.83L7.41,18.41M7.41,12.41L6,11L12,5L18,11L16.59,12.41L12,7.83L7.41,12.41Z");
      return `
        ${K} > summary { cursor: pointer; list-style: none; position: relative; box-sizing: border-box; padding-right: 30px;
          min-height: 28px; -webkit-tap-highlight-color: transparent; }
        ${K} > summary::-webkit-details-marker { display: none; }
        ${K} > summary::marker { content: ""; }
        ${K} > summary::after { content: ""; position: absolute; right: 4px; top: 50%; width: 22px; height: 22px;
          margin: -11px 0 0; padding: 0; border: 0; transform: none; background: ${runter} center / 22px 22px no-repeat; }
        ${K}[open] > summary::after { background-image: ${hoch}; }
        ${K}[open]::after { content: "Zuklappen"; display: block; box-sizing: content-box; height: 20px; line-height: 20px;
          margin: 8px 0 0; padding: 10px 30px 10px 4px; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.3));
          color: var(--secondary-text-color, #727272); font-size: 13px; font-weight: 400; text-align: left; cursor: pointer;
          background: ${hoch} right 4px center / 22px 22px no-repeat; -webkit-tap-highlight-color: transparent; }
      `;
    }
  }
  PebsKlappen.gebunden = new WeakMap();
  // ------------------------------------------------------------------ Ende „Auf- und Zuklappen“

  // ------------------------------------------------------------------ Fragezeichen und Zahnrad (gleich in allen peBs-Karten)
  // Über der Karte steht rechts außen eine schmale Zeile mit zwei Zeichen: Fragezeichen = Erklärungen (grün umrandet),
  // Zahnrad = Einstellungen (blau umrandet). Nur die Zeichen öffnen (nicht die Zeile, kein Pfeil nach unten); der Bereich
  // geht direkt darunter auf und schiebt die Karte nach unten. Oben und unten hat er je eine Zeile in der Rahmenfarbe mit
  // Pfeil nach oben, die auf ganzer Breite schließt. Die Erklärungen sind nach Abschnitten gegliedert (Balken über die
  // ganze Breite): „Zu den Einstellungen“ (nur solange sie offen sind), „Zum Reiter …“ (nur der gerade offene), „Allgemein“.
  // Muster: peBs FRITZ!Box-Infos 1.14.0 (Wünsche des Nutzers vom 30.12.2026); Stand des Bausteins: 30.12.2026.
  //
  // Einbinden (Karten, die alles neu zeichnen – shadowRoot.innerHTML = …):
  //   direkt nach dem Zeichnen, vor dem Anbinden der Klicks:
  //     PebsLeiste.zeichnen(this, { hilfe: () => [[titel, html], …], einst: () => html, geaendert: bool, neu: () => this._render() });
  //   hilfe  – Abschnitte der Erklärungen; leere fallen weg. Fehlt hilfe, gibt es kein Fragezeichen.
  //   einst  – eigene Einstellungen der Karte als HTML (wird in den blauen Bereich gesetzt). Fehlt einst, zeigt die Karte
  //            das Zahnrad nur, wenn „peBs Menü-Zahlen“ Schalter für sie hat (es fragt dann pebsEinstellungenPlatz() ab).
  //   einstHilfe – Erklärung zu den Einstellungen (HTML), steht bei offenen Einstellungen als erster Abschnitt.
  //   geaendert – oranger Punkt am Zahnrad (nicht gespeicherte Änderungen).
  //   schonen – true: Erklärungen und Einstellungen nur bei Änderung neu setzen, die Einstellungen nie, während darin
  //            getippt wird (für Karten, die nur Teile neu zeichnen und ihre Klicks an der Wurzel abfangen).
  //   neu    – zeichnet die Karte neu, wenn ein Bereich auf- oder zugeht. Fehlt neu (Karten, die ihr Gerüst nur einmal bauen),
  //            zeichnet nur der Baustein seine Zeile und Bereiche neu.
  //   In der Karte außerdem: pebsEinstellungenPlatz() { return PebsLeiste.platz(this); }
  // Der Baustein hält seine Zeile und die beiden Bereiche in einem eigenen Knoten und setzt ihn nach jedem Zeichnen wieder
  // an den Anfang – so überleben die Schalter von „peBs Menü-Zahlen“ das Neuzeichnen. Offen/zu merkt er sich selbst:
  // PebsLeiste.offen(karte, "einst" | "hilfe") und PebsLeiste.oeffnen(karte, name, auf = true, zeichnen = true).
  class PebsLeiste {
    static stand(karte) {
      return (karte._pl ||= { hilfe: false, einst: false, mz: 0, knoten: null, opt: {}, gebunden: false });
    }

    static offen(karte, name) { return !!PebsLeiste.stand(karte)[name === "hilfe" ? "hilfe" : "einst"]; }

    static oeffnen(karte, name, auf = true, zeichnen = true) {
      const p = PebsLeiste.stand(karte), n = name === "hilfe" ? "hilfe" : "einst";
      if (p[n] === !!auf) return;
      p[n] = !!auf;
      if (!zeichnen) return;
      if (typeof p.opt.neu === "function") p.opt.neu(); else PebsLeiste.zeichnen(karte, p.opt); // ohne „neu“ zeichnet nur der Baustein neu
    }

    // Für „peBs Menü-Zahlen“ (ab 2.14.0): Platz für seine Schalter, solange die Einstellungen offen sind
    static platz(karte) {
      const p = PebsLeiste.stand(karte), neu = !PebsLeiste.mzDa(p);
      p.mz = Date.now();
      if (neu && p.knoten) PebsLeiste.leiste(karte); // jetzt ist bekannt, dass es Schalter gibt: Zahnrad zeigen
      return p.einst && p.knoten ? p.knoten.querySelector("#pl-mz") : null;
    }

    static mzDa(p) { return Date.now() - p.mz < 20000; }

    static esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }

    static bauen(karte) {
      const p = PebsLeiste.stand(karte);
      if (p.knoten) return p.knoten;
      const k = p.knoten = document.createElement("div");
      k.id = "pl";
      const zu = (name, icon, text) => `<div id="pl-${name}" class="pl pl-${name}" hidden><button type="button" class="pl-zu" data-pl="${name}-zu" title="${text} schließen"><ha-icon icon="${icon}"></ha-icon><span>${text}</span><i class="pl-version"></i><b>▴</b></button><div id="pl-${name}-inhalt" class="pl-inhalt"></div>${name === "einst" ? `<div id="pl-mz" class="pl-inhalt pl-mz"></div>` : ""}<button type="button" class="pl-zu unten" data-pl="${name}-zu" data-unten="1" title="${text} schließen"><b>▴</b>${text} schließen</button></div>`;
      k.innerHTML = `<style>${PebsLeiste.stil()}</style><div id="pl-leiste"></div>${zu("hilfe", "mdi:help-circle-outline", "Erklärungen")}${zu("einst", "mdi:cog-outline", "Einstellungen")}`;
      return k;
    }

    static binden(karte) {
      const p = PebsLeiste.stand(karte), w = karte.shadowRoot;
      if (p.gebunden || !w || typeof w.addEventListener !== "function") return;
      p.gebunden = true;
      w.addEventListener("click", (ev) => {
        const el = (ev.composedPath?.() || []).find((x) => x?.dataset?.pl);
        if (!el || !p.knoten?.contains(el)) return;
        ev.stopPropagation();
        const a = el.dataset.pl;
        if (a === "hilfe") PebsLeiste.oeffnen(karte, "hilfe", !p.hilfe);
        else if (a === "einst") PebsLeiste.oeffnen(karte, "einst", !p.einst);
        else if (a === "hilfe-zu" || a === "einst-zu") {
          PebsLeiste.oeffnen(karte, a.startsWith("hilfe") ? "hilfe" : "einst", false);
          // unten geschlossen: die Zeile mit den Zeichen wieder ins Bild holen (nur so weit wie nötig)
          if (el.dataset.unten) {
            const z = p.knoten.querySelector("#pl-leiste");
            if (typeof PebsPosition !== "undefined" && PebsPosition.zeigen) PebsPosition.zeigen(z);
          }
        }
      }, true);
    }

    static leiste(karte) {
      const p = PebsLeiste.stand(karte), o = p.opt, ziel = p.knoten.querySelector("#pl-leiste");
      const mitHilfe = typeof o.hilfe === "function", mitEinst = typeof o.einst === "function" || PebsLeiste.mzDa(p);
      if (!mitEinst && p.einst) p.einst = false;
      const html = !mitHilfe && !mitEinst ? "" : `<div class="pl-leiste">${mitHilfe ? `<button type="button" class="pl-knopf pl-k-hilfe${p.hilfe ? " an" : ""}" data-pl="hilfe" aria-expanded="${p.hilfe}" aria-label="Erklärungen" title="Erklärungen zu dem, was gerade offen ist"><ha-icon icon="mdi:help-circle-outline"></ha-icon></button>` : ""}${mitEinst ? `<button type="button" class="pl-knopf pl-k-einst${p.einst ? " an" : ""}" data-pl="einst" aria-expanded="${p.einst}" aria-label="Einstellungen" title="Einstellungen${o.geaendert ? " – nicht gespeicherte Änderungen" : ""}"><ha-icon icon="mdi:cog-outline"></ha-icon>${o.geaendert ? `<span class="pl-punkt">•</span>` : ""}</button>` : ""}</div>`;
      if (p.leisteHtml !== html) { ziel.innerHTML = html; p.leisteHtml = html; }
    }

    static zeichnen(karte, opt = {}) {
      const w = karte.shadowRoot;
      if (!w || typeof document === "undefined" || typeof w.insertBefore !== "function") return; // Tests ohne echtes DOM: ohne Zeile
      const p = PebsLeiste.stand(karte);
      p.opt = opt;
      const k = PebsLeiste.bauen(karte);
      PebsLeiste.binden(karte);
      if (w.firstChild !== k) w.insertBefore(k, w.firstChild);
      // Versionsnummer der Karte rechts in der Kopfzeile beider Bereiche (opt.version), statt unten in den Erklärungen
      k.querySelectorAll(".pl-version").forEach((v) => { const nr = opt.version || karte.pebsVersion; const s = nr ? `Version ${nr}` : ""; if (v.textContent !== s) v.textContent = s; });
      PebsLeiste.leiste(karte);
      const teil = (titel, html) => (html ? `<div class="pl-teil"><div class="pl-titel">${titel}</div>${html}</div>` : "");
      const hilfe = k.querySelector("#pl-hilfe"), einst = k.querySelector("#pl-einst");
      // zuerst die Einstellungen: Ihre Erklärung („Zu den Einstellungen“) kann dabei erst entstehen
      einst.hidden = !p.einst;
      const eigen = p.einst && typeof opt.einst === "function" ? opt.einst() || "" : "";
      const ziel = k.querySelector("#pl-einst-inhalt");
      // schonen: Bereich nur bei Änderung neu setzen und nie, während darin getippt wird (Karten, die nur Teile neu zeichnen)
      const aktiv = w.activeElement, tippt = opt.schonen && aktiv && ziel.contains(aktiv) && /^(INPUT|TEXTAREA|SELECT)$/.test(aktiv.tagName);
      if (!(opt.schonen && (tippt || p.einstHtml === eigen))) { ziel.innerHTML = eigen; p.einstHtml = eigen; }
      ziel.hidden = !eigen;
      const hilfeAuf = p.hilfe && typeof opt.hilfe === "function";
      hilfe.hidden = !hilfeAuf;
      const hilfeHtml = hilfeAuf
        ? (p.einst && opt.einstHilfe ? teil("Zu den Einstellungen", typeof opt.einstHilfe === "function" ? opt.einstHilfe() : opt.einstHilfe) : "")
          + (opt.hilfe() || []).filter(Boolean).map(([t, h]) => teil(t, h)).join("")
        : "";
      // schonen: Aufgeklapptes bleibt offen, solange sich der Text nicht ändert
      if (!(opt.schonen && p.hilfeHtml === hilfeHtml)) { k.querySelector("#pl-hilfe-inhalt").innerHTML = hilfeHtml; p.hilfeHtml = hilfeHtml; }
    }

    static stil() {
      const grund = "var(--card-background-color, var(--ha-card-background, #fff))";
      return `
        #pl { display: block; color: var(--primary-text-color); font-size: 14px; }
        .pl-leiste { display: flex; justify-content: flex-end; align-items: center; gap: 2px; min-height: 32px; padding: 0 8px; }
        .pl-knopf { position: relative; flex: none; display: flex; align-items: center; justify-content: center; width: 40px; height: 32px; padding: 0; border: 0; border-radius: 8px; background: none; color: var(--secondary-text-color); cursor: pointer; --mdc-icon-size: 20px; }
        .pl-knopf:hover, .pl-knopf:focus-visible { color: var(--primary-color); background: color-mix(in srgb, var(--primary-color) 10%, transparent); outline: none; }
        .pl-knopf.pl-k-einst.an { color: #1976d2; } .pl-knopf.pl-k-hilfe.an { color: var(--success-color, #43a047); }
        .pl-punkt { position: absolute; top: -2px; right: 4px; font-size: 20px; line-height: 1; color: var(--accent-color, #ff9800); }
        .pl { --pl-farbe: #1976d2; --pl-grund: color-mix(in srgb, var(--primary-text-color) 7%, ${grund}); --pl-kopf: color-mix(in srgb, var(--primary-text-color) 28%, ${grund});
          margin: 0 8px 8px; border: 2px solid var(--pl-farbe); border-radius: 12px; overflow: hidden; background: var(--pl-grund); color: var(--primary-text-color); }
        .pl[hidden], .pl-inhalt[hidden] { display: none; }
        .pl-hilfe { --pl-farbe: var(--success-color, #43a047); --pl-grund: color-mix(in srgb, var(--success-color, #43a047) 9%, ${grund}); --pl-kopf: color-mix(in srgb, var(--success-color, #43a047) 46%, ${grund}); }
        .pl-zu { display: flex; align-items: center; gap: 8px; width: 100%; min-height: 26px; margin: 0; padding: 2px 12px; border: 0; border-radius: 0; background: var(--pl-farbe); font: inherit; font-size: 13px; font-weight: 600; color: #fff; cursor: pointer; text-align: left; --mdc-icon-size: 16px; }
        .pl-zu span { flex: 1; min-width: 0; } .pl-zu .pl-version { flex: none; font-style: normal; font-weight: 400; font-size: 12px; opacity: .9; } .pl-zu b { flex: none; font-size: 13px; padding: 0 6px; }
        .pl-zu.unten { justify-content: center; font-weight: 500; } .pl-zu.unten b { padding: 0 6px 0 0; }
        .pl-inhalt { padding: 6px 12px 8px; } .pl-mz:empty { display: none; } .pl-inhalt:not([hidden]) + .pl-mz { border-top: 1px solid var(--divider-color); }
        .pl-titel { margin: 10px -12px 4px; padding: 6px 12px; background: var(--pl-kopf); font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; color: var(--primary-text-color); }
        .pl-hilfe .pl-inhalt { padding-top: 0; } .pl-hilfe .pl-teil:first-child > .pl-titel { margin-top: 0; }
        .pl-einst #pl-einst-inhalt h3, .pl-einst #pl-einst-inhalt h4 { margin: 14px -12px 8px; padding: 6px 12px; background: var(--pl-kopf); font-size: 13.5px; font-weight: 700; display: flex; align-items: center; gap: 6px; }
        .pl-einst #pl-einst-inhalt > :first-child > h4:first-child, .pl-einst #pl-einst-inhalt > h4:first-child { margin-top: -6px; }
        /* Einstellungen, die die Karte bisher als eigenen Kasten (.einst) in sich zeigte: ohne dessen Rahmen */
        #pl .pl-einst .einst { border: 0; border-radius: 0; padding: 0; margin: 0; background: none; }
        /* Einstellungen, die die Karte bisher als Fenster (.dialog) zeigte: hier ohne Kasten, Schatten und feste Breite */
        #pl .pl-einst .dialog { position: static; width: auto; max-width: none; max-height: none; margin: 0; padding: 0; border: 0; border-radius: 0; box-shadow: none; background: none; overflow: visible; transform: none; animation: none; }
        /* … oder als Kasten in der Kopfzeile (.panel.settings mit eigener Überschrift .p-title) */
        #pl .pl-einst .panel { max-width: none; margin: 0; padding: 0; border: 0; border-radius: 0; box-shadow: none; background: none; }
        #pl .pl-einst .panel > .p-title:first-child { display: none; }
        /* Erklärungen als Zeilen – gleich, wie die Karte ihre zugeklappten Erklärungen baut (details.pebs-hilfe, .hilfe, .erkl …) */
        #pl .pl-hilfe details { margin: 0; padding: 0; border: 0; border-radius: 0; background: none; box-shadow: none; }
        #pl .pl-hilfe details + details { border-top: 1px solid color-mix(in srgb, var(--pl-farbe) 18%, transparent); }
        #pl .pl-hilfe details > summary { display: flex; align-items: center; gap: 6px; margin: 0; padding: 8px 0; font-size: 14px; font-weight: 400; color: var(--primary-text-color); cursor: pointer; list-style: none; }
        #pl .pl-hilfe details > summary::-webkit-details-marker { display: none; }
        #pl .pl-hilfe details > summary ha-icon { --mdc-icon-size: 18px; flex: none; color: var(--secondary-text-color); transform: none; }
        #pl .pl-hilfe details > summary .pebs-hilfe-pfeil, #pl .pl-hilfe details > summary .pfeil, #pl .pl-hilfe details > summary ha-icon[icon^="mdi:chevron"] { display: none; }
        #pl .pl-hilfe details > :not(summary) { font-size: 13.5px; line-height: 1.45; color: var(--primary-text-color); }
        #pl .pl-hilfe details ul { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 5px; }
        #pl .pl-hilfe details p { margin: 6px 0 0; }
        /* Aufklappbare Zeilen hinterlegt: zugeklappt grau, aufgeklappt oben und unten in der Farbe des Bereichs (hellgrün bzw. hellblau) */
        .pl { --pl-zeile: color-mix(in srgb, var(--primary-text-color) 9%, var(--pl-grund)); --pl-zeile-offen: color-mix(in srgb, var(--pl-farbe) 26%, var(--pl-grund)); }
        #pl .pl details > summary { background-color: var(--pl-zeile); }
        #pl .pl details[open] > summary, #pl .pl details[open]::after { background-color: var(--pl-zeile-offen); }
        #pl .pl details[open]::after { border-top: 0; color: var(--primary-text-color); }
        #pl .pl-hilfe details > summary { margin: 0 -12px; padding: 4px 42px 4px 12px; min-height: 0; }
        #pl .pl-hilfe details > summary::after { right: 12px; }
        #pl .pl-hilfe details[open]::after { margin: 10px -12px 0; padding: 2px 42px 2px 12px; background-position: right 12px center; }
        #pl .pl-einst details[open]::after { padding-top: 2px; padding-bottom: 2px; }
        /* Keine feinen Trennlinien zwischen den Abschnitten der Einstellungen: Die Überschriften-Balken trennen schon */
        #pl .pl-einst #pl-einst-inhalt section { border-top: 0; border-bottom: 0; margin: 0; padding: 0; }
        /* Kein Leerraum vor den Überschriften-Balken: oben direkt unter der Kopfzeile, dazwischen nur 6 px Luft zum Inhalt davor */
        #pl .pl-einst .pl-inhalt { padding-top: 0; }
        #pl .pl-einst #pl-einst-inhalt h3, #pl .pl-einst #pl-einst-inhalt h4 { margin-top: 6px; }
        #pl .pl-einst #pl-einst-inhalt > :first-child > h3:first-child, #pl .pl-einst #pl-einst-inhalt > :first-child > h4:first-child, #pl .pl-einst #pl-einst-inhalt > h3:first-child, #pl .pl-einst #pl-einst-inhalt > h4:first-child { margin-top: 0; }
        #pl .pl-einst #pl-einst-inhalt section > :last-child { margin-bottom: 0; }
        #pl .pl-einst #pl-einst-inhalt hr { display: none; }
        #pl .pl-hilfe details > :not(summary) { margin-top: 8px; }
        @media print { #pl { display: none; } }
      `;
    }
  }
  // ------------------------------------------------------------------ Ende „Fragezeichen und Zahnrad“

  // ------------------------------------------------------------------ Mit zwei Fingern zoomen (gleich in allen peBs-Karten)
  // Jede angezeigte Datei (Seiten eines PDFs, Bild, Foto) lässt sich mit zwei Fingern größer und kleiner ziehen – die Stelle
  // zwischen den Fingern bleibt dabei stehen. Am Rechner dasselbe mit Strg + Mausrad bzw. der Zwei-Finger-Geste am Touchpad.
  // Gezoomt wird nur die Datei in ihrem Rahmen (der Behälter mit eigenem Rollbalken), nie die ganze Seite.
  // Einbinden: PebsZoom.anbinden(shadowRoot, { wahl, stand, ende, min, max }) – mehrfaches Anbinden schadet nicht.
  //   wahl   CSS-Auswahl der Behälter (rollbar, enthalten <img> bzw. <canvas>), z. B. ".ent-dok-seiten"
  //   stand  (behaelter) → jetziger Zoom der Karte (1 = so breit wie der Platz); fehlt er, merkt sich der Baustein den Zoom
  //   ende   (behaelter, zoom) → nach der Geste: die Karte übernimmt den Zoom (Knöpfe, Prozent, PDF scharf neu zeichnen)
  // Während der Geste setzt der Baustein nur die Breite der Bilder/Seiten (Höhe folgt) und hält die Stelle fest; der Behälter
  // trägt solange die Klasse „pebs-zoomt“, mit Zoom über 1 die Klasse „pebs-gezoomt“ (z. B. für align-items: flex-start).
  // Im CSS der Karte für die Behälter: touch-action: pan-x pan-y (sonst zoomt mancher Browser die ganze Seite).
  // Einzelnes Foto ohne Zoom-Knöpfe: <div class="pebs-zb"><img …></div>, dazu { wahl: ".pebs-zb", min: 1 } ohne stand/ende und
  // im CSS .pebs-zb { overflow: auto; max-height: …; touch-action: pan-x pan-y; } – bei 100 % sieht es aus wie vorher.
  // PDF nach der Geste: PebsZoom.scharf(…) zeichnet die Seiten in der neuen Größe nach und tauscht sie erst aus, wenn sie
  // fertig sind (kein weißes Aufblitzen, der Ausschnitt bleibt). PebsZoom.skala(…) begrenzt die Bildpunkte je Seite.
  const PebsZoom = {
    MIN: 0.5,
    MAX: 5, // gleiche Grenzen wie in der Vorschau des peBs Assistenten (dort eigenes Verfahren: _fingerZoom)
    PIXEL: 16000000, // höchstens so viele Bildpunkte je gezeichneter Seite – mehr zeigt das Gerät als leere Fläche
    PIXEL_ALLE: 80000000, // und für alle gezeichneten Seiten zusammen (Arbeitsspeicher am Handy)
    /* Maßstab für pdf.js: Seite v1 (Maßstab 1) in css Pixel Breite, scharf für die Pixeldichte, aber nie zu groß */
    skala(v1, css, seiten = 1) {
      const dichte = Math.min(window.devicePixelRatio || 1, 3);
      const grenze = Math.min(PebsZoom.PIXEL, PebsZoom.PIXEL_ALLE / Math.max(1, seiten));
      return Math.min((css / v1.width) * dichte, Math.sqrt(grenze / Math.max(1, v1.width * v1.height)));
    },
    /* Gezeichnete Seiten (canvas 1 = Seite 1 …) in ihrer jetzigen Breite scharf neu zeichnen. gilt() = false bricht ab. */
    async scharf(pdf, behaelter, gilt, aufgaben = []) {
      const alte = [...behaelter.querySelectorAll("canvas")];
      for (let i = 0; i < alte.length; i++) {
        if (!gilt()) return;
        try {
          const seite = await pdf.getPage(i + 1);
          const alt = alte[i];
          const viewport = seite.getViewport({ scale: PebsZoom.skala(seite.getViewport({ scale: 1 }), alt.offsetWidth, alte.length) });
          const neu = document.createElement("canvas");
          neu.width = Math.floor(viewport.width);
          neu.height = Math.floor(viewport.height);
          neu.className = alt.className;
          neu.style.cssText = alt.style.cssText;
          const aufgabe = seite.render({ canvas: neu, viewport });
          aufgaben.push(aufgabe);
          await aufgabe.promise;
          if (!gilt()) return;
          neu.style.cssText = alt.style.cssText;
          alt.replaceWith(neu);
        } catch (_err) { return; } // abgebrochen: die bisherigen Seiten bleiben stehen
      }
    },
    anbinden(wurzel, wahlen = {}) {
      if (!wurzel || !wahlen.wahl) return;
      const liste = wurzel.__pebsZoom || (wurzel.__pebsZoom = []);
      if (liste.some((w) => w.wahl === wahlen.wahl)) return;
      liste.push(wahlen);
      if (liste.length > 1) return; // die Hörer gibt es schon
      let g = null; // laufende Geste
      const finde = (ziel) => {
        for (const w of liste) {
          const el = ziel?.closest?.(w.wahl);
          if (el) return { el, w };
        }
        return null;
      };
      const teile = (el) => [...el.querySelectorAll("img, canvas")].filter((t) => t.offsetWidth > 0);
      const beginnen = (el, w, x, y) => {
        const jetzt = Number(w.stand ? w.stand(el) : el.__pebsZ) || 1;
        const alle = teile(el);
        // die Stelle unter den Fingern: das Bild bzw. die Seite dort und der Punkt darin als Anteil
        const weg = (t) => { const q = t.getBoundingClientRect(); return Math.max(q.top - y, y - q.bottom, 0); };
        const bei = alle.length ? alle.reduce((m, t) => (weg(t) < weg(m) ? t : m)) : null;
        const q = bei?.getBoundingClientRect();
        return {
          el, w, z0: jetzt, z: jetzt, bei,
          rx: q ? (x - q.left) / q.width : 0, ry: q ? (y - q.top) / q.height : 0,
          teile: alle.map((t) => ({ t, basis: t.offsetWidth / jetzt })),
        };
      };
      const setzen = (z, x, y) => {
        z = Math.min(g.w.max || PebsZoom.MAX, Math.max(g.w.min || PebsZoom.MIN, z));
        g.z = z; g.x = x; g.y = y;
        const normal = !g.w.ende && z <= 1.01; // einzelnes Foto: bei 100 % wieder genau wie vorher
        for (const { t, basis } of g.teile) {
          t.style.maxWidth = t.style.maxHeight = normal ? "" : "none";
          t.style.width = normal ? "" : `${Math.round(basis * z)}px`;
          t.style.height = normal ? "" : "auto";
        }
        g.el.classList.add("pebs-zoomt");
        g.el.classList.toggle("pebs-gezoomt", z > 1.01);
        const q = g.bei?.getBoundingClientRect();
        if (!q) return;
        g.el.scrollLeft += q.left + g.rx * q.width - x;
        g.el.scrollTop += q.top + g.ry * q.height - y;
      };
      const beenden = () => {
        if (!g) return;
        if (g.x !== undefined && g.z !== 1 && Math.abs(g.z - 1) < 0.06) setzen(1, g.x, g.y); // knapp daneben: wieder volle Breite
        const fertig = g;
        g = null;
        fertig.el.classList.remove("pebs-zoomt");
        const z = Math.round(fertig.z * 100) / 100;
        fertig.el.__pebsZ = z;
        if (Math.abs(z - fertig.z0) < 0.005) return;
        try { fertig.w.ende?.(fertig.el, z); } catch (_err) { /* die Ansicht bleibt, wie sie ist */ }
      };
      const mitte = (a, b) => [(a.clientX + b.clientX) / 2, (a.clientY + b.clientY) / 2];
      const abstand = (a, b) => Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY) || 1;

      wurzel.addEventListener("touchstart", (ev) => {
        if (ev.touches.length !== 2) { if (ev.touches.length > 2) beenden(); return; }
        const f = finde(ev.target);
        if (!f) return;
        const [a, b] = ev.touches;
        const [x, y] = mitte(a, b);
        g = beginnen(f.el, f.w, x, y);
        g.d0 = abstand(a, b);
        if (ev.cancelable) ev.preventDefault();
      }, { passive: false });
      wurzel.addEventListener("touchmove", (ev) => {
        if (!g || ev.touches.length !== 2) return;
        if (ev.cancelable) ev.preventDefault();
        const [a, b] = ev.touches;
        const [x, y] = mitte(a, b);
        setzen(g.z0 * (abstand(a, b) / g.d0), x, y);
      }, { passive: false });
      const los = (ev) => { if (g && ev.touches.length < 2) beenden(); };
      wurzel.addEventListener("touchend", los);
      wurzel.addEventListener("touchcancel", los);

      // Rechner: Strg + Mausrad, Zwei-Finger-Geste am Touchpad (kommt als Mausrad mit Strg an)
      let radZeit = 0;
      wurzel.addEventListener("wheel", (ev) => {
        if (!ev.ctrlKey) return;
        const f = finde(ev.target);
        if (!f) return;
        ev.preventDefault();
        if (!g || g.el !== f.el || g.rad !== true) {
          beenden();
          g = beginnen(f.el, f.w, ev.clientX, ev.clientY);
          g.rad = true;
        }
        const schritt = Math.max(-60, Math.min(60, ev.deltaY));
        setzen(g.z * Math.exp(-schritt / 300), ev.clientX, ev.clientY);
        clearTimeout(radZeit);
        radZeit = setTimeout(() => { if (g?.rad) beenden(); }, 260);
      }, { passive: false });
    },
  };

  // ------------------------------------------------------------------ ✕ zum Leeren (gleich in allen peBs-Karten)
  // Jedes Eingabe- und Suchfeld (Text, Zahl, Suche, E-Mail, Telefon, Passwort, mehrzeilig) zeigt rechts ein ✕, sobald etwas
  // drinsteht: in Suchfeldern immer, in den anderen Feldern, solange man darin schreibt (am Rechner auch beim Darüberfahren).
  // Ein Tipp aufs ✕ leert das Feld und meldet das der Karte wie getippt: „input“ sofort, „change“ beim Verlassen des Felds –
  // oder sofort, wenn das Feld nicht ausgewählt war. Ein Suchfeld, das nicht ausgewählt war, wird dabei nicht ausgewählt
  // (am Handy geht keine Tastatur auf). Strg+Z direkt danach holt den Text zurück. Am Aufbau der Karte ändert sich nichts:
  // Das ✕ ist ein Hintergrundbild im Feld, ein Tipp in seinen Bereich wird abgefangen. Ohne ✕ bleiben Datum und Uhrzeit,
  // schreibgeschützte Felder und Felder mit data-pebs-x="aus" (z. B. mit eigenem Knopf zum Leeren).
  // Einbinden: PebsLeeren.anbinden(shadowRoot) – auch für Fenster mit eigener Wurzel; mehrfaches Anbinden schadet nicht.
  class PebsLeeren {
    static anbinden(wurzel) {
      if (!wurzel) return null;
      let l = PebsLeeren.gebunden.get(wurzel);
      if (!l) {
        l = new PebsLeeren(wurzel);
        PebsLeeren.gebunden.set(wurzel, l);
      }
      return l;
    }

    constructor(wurzel) {
      this.wurzel = wurzel;
      this.treffer = null;
      this.ueber = null;
      try {
        const blatt = new CSSStyleSheet();
        blatt.replaceSync(PebsLeeren.stil());
        wurzel.adoptedStyleSheets = [...(wurzel.adoptedStyleSheets || []), blatt];
      } catch (e) {
        return; // ältere Browser oder Tests ohne echtes DOM: ohne ✕
      }
      if (typeof wurzel.addEventListener !== "function") return;
      this.markieren(wurzel);
      if (typeof MutationObserver !== "undefined") {
        new MutationObserver((liste) => {
          for (const m of liste) for (const n of m.addedNodes) if (n.nodeType === 1) this.markieren(n);
        }).observe(wurzel, { childList: true, subtree: true });
      }
      const an = (art, f) => wurzel.addEventListener(art, f, true);
      an("pointerdown", (e) => this.runter(e));
      an("mousedown", (e) => {
        // Ohne frisches pointerdown hier prüfen: Am Handy schluckt der Griff zum Vergrößern niedriger Textfelder (unten rechts,
        // für Finger größer) die Berührung, nur mousedown und click kommen an (seit 28.12.2026).
        const t = this.treffer;
        if (!t || t.el !== e.target || Date.now() - t.zeit > 2500) this.runter(e);
        if (this.treffer && this.treffer.el === e.target) e.preventDefault(); // Fokus und Einfügemarke bleiben, wo sie sind
      });
      an("click", (e) => this.klick(e));
      an("pointerover", (e) => {
        if (e.pointerType === "mouse") this.breite(e.target);
      });
      an("pointermove", (e) => this.zeiger(e));
      an("pointerout", (e) => {
        if (e.target === this.ueber) this.zeiger(null);
      });
      an("focusin", (e) => this.breite(e.target));
      an("focusout", (e) => this.verlassen(e.target));
      an("input", (e) => {
        if (e.isTrusted && e.target) delete e.target._pebsLeerAlt; // danach selbst getippt: Strg+Z wie gewohnt
        if (e.target && e.target.localName === "textarea") this.breite(e.target); // Rollbalken kann dazukommen
      });
      an("change", (e) => {
        if (e.target) delete e.target._pebsLeerOffen;
      });
      an("keydown", (e) => this.taste(e));
    }

    static feld(el) {
      if (!el || el.nodeType !== 1) return false;
      if (el.localName === "textarea") return true;
      return el.localName === "input" && PebsLeeren.TYPEN.includes(el.type);
    }

    static suche(el) {
      if (el.type === "search" || el.getAttribute("role") === "searchbox") return true;
      const d = el.dataset ? Object.values(el.dataset) : [];
      const text = [el.name, el.getAttribute("class"), el.getAttribute("aria-label"), el.getAttribute("placeholder"), ...d].join(" ");
      return /such|search|filter/i.test(text);
    }

    // Felder kennzeichnen; ohne Platzhalter bekommen sie einen leeren, damit :placeholder-shown „leer“ anzeigt
    markieren(knoten) {
      const liste = PebsLeeren.feld(knoten) ? [knoten] : knoten.querySelectorAll ? knoten.querySelectorAll("input, textarea") : [];
      for (const el of liste) {
        if (!PebsLeeren.feld(el) || el.hasAttribute("data-pebs-x")) continue;
        const suche = PebsLeeren.suche(el);
        el.setAttribute("data-pebs-x", suche ? "suche" : "");
        if (!(el.getAttribute("placeholder") || "").trim()) el.setAttribute("placeholder", " ");
        if (suche && el.isConnected) this.breite(el);
      }
    }

    aktiv(el) {
      const a = el && el.getAttribute("data-pebs-x");
      return a !== null && a !== undefined && a !== "aus";
    }

    // Schmale Felder bekommen ein kleineres ✕; in mehrzeiligen Feldern rückt es links neben den Rollbalken
    breite(el) {
      if (!PebsLeeren.feld(el) || !this.aktiv(el)) return;
      if (el.localName === "textarea") {
        const st = getComputedStyle(el);
        const rb = el.offsetWidth - el.clientWidth - (parseFloat(st.borderLeftWidth) || 0) - (parseFloat(st.borderRightWidth) || 0);
        const neu = rb > 0 ? `${rb}px` : "";
        if (el.style.getPropertyValue("--pebs-x-rb") !== neu) {
          if (neu) el.style.setProperty("--pebs-x-rb", neu);
          else el.style.removeProperty("--pebs-x-rb");
        }
        return;
      }
      const w = el.offsetWidth;
      if (w) el.toggleAttribute("data-pebs-x-eng", w < 110);
    }

    leer(el) {
      try {
        return el.matches(":placeholder-shown");
      } catch (e) {
        return !el.value;
      }
    }

    // Ist das ✕ gerade zu sehen?
    sichtbar(el, e) {
      if (!this.aktiv(el) || el.readOnly || el.disabled || this.leer(el)) return false;
      if (el.getAttribute("data-pebs-x") === "suche" || this.wurzel.activeElement === el) return true;
      if (!e || e.pointerType !== "mouse") return false;
      try {
        return matchMedia("(any-hover: hover)").matches;
      } catch (x) {
        return true;
      }
    }

    // Liegt der Zeiger auf dem ✕? Rechts im Feld, bei mehrzeiligen Feldern oben rechts
    imX(el, e) {
      const r = el.getBoundingClientRect();
      if (!r.width) return false;
      const st = getComputedStyle(el);
      const rechts = el.localName === "textarea" // mehrzeilig: links vom Rollbalken
        ? r.left + (parseFloat(st.borderLeftWidth) || 0) + el.clientWidth
        : r.right - (parseFloat(st.borderRightWidth) || 0);
      const breite = el.hasAttribute("data-pebs-x-eng") ? 26 : 34;
      if (e.clientX < rechts - breite || e.clientX > rechts + 1) return false;
      if (el.localName === "textarea") return e.clientY <= r.top + (parseFloat(st.borderTopWidth) || 0) + 34;
      return true;
    }

    runter(e) {
      this.treffer = null;
      const el = e.target;
      if (e.button || !PebsLeeren.feld(el) || !this.sichtbar(el, e) || !this.imX(el, e)) return;
      this.treffer = { el, fokus: this.wurzel.activeElement === el, zeit: Date.now() };
    }

    klick(e) {
      const t = this.treffer;
      this.treffer = null;
      if (!t || t.el !== e.target || e.button || Date.now() - t.zeit > 2500 || !this.imX(t.el, e)) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      this.leeren(t.el, t.fokus);
    }

    leeren(el, fokus) {
      el._pebsLeerAlt = el.value;
      el.value = "";
      this.melden(el, fokus);
      if (fokus && !el.isConnected) this.wiederfinden(el); // die Karte hat das Feld neu gezeichnet: dort weiterschreiben
    }

    // input sofort; change beim Verlassen des Felds wie beim Tippen – oder sofort, wenn es nicht ausgewählt ist
    melden(el, fokus) {
      let ereignis;
      try {
        ereignis = new InputEvent("input", { bubbles: true, composed: true, inputType: "deleteContentBackward" });
      } catch (x) {
        ereignis = new Event("input", { bubbles: true, composed: true });
      }
      el.dispatchEvent(ereignis);
      if (fokus && el.isConnected && this.wurzel.activeElement === el) el._pebsLeerOffen = true;
      else el.dispatchEvent(new Event("change", { bubbles: true }));
    }

    verlassen(el) {
      if (!el || !el._pebsLeerOffen) return;
      delete el._pebsLeerOffen;
      el.dispatchEvent(new Event("change", { bubbles: true }));
    }

    wiederfinden(alt) {
      const merkmal = (el) => [el.localName, el.type, el.name, el.getAttribute("class"),
        ...[...el.attributes].filter((a) => a.name.startsWith("data-") && !a.name.startsWith("data-pebs-x")).map((a) => `${a.name}=${a.value}`)].join("|");
      const m = merkmal(alt);
      const gleich = [...this.wurzel.querySelectorAll("input, textarea")].filter((el) => merkmal(el) === m);
      if (gleich.length === 1) {
        try {
          gleich[0].focus({ preventScroll: true });
        } catch (x) {
          /* nichts */
        }
      }
    }

    // Strg+Z gleich nach dem Leeren holt den Text zurück
    taste(e) {
      const el = e.target;
      if (!el || el._pebsLeerAlt === undefined || el.value !== "") return;
      if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || String(e.key).toLowerCase() !== "z") return;
      e.preventDefault();
      const alt = el._pebsLeerAlt;
      delete el._pebsLeerAlt;
      el.value = alt;
      const offen = el._pebsLeerOffen;
      delete el._pebsLeerOffen;
      el.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
      if (!offen) el.dispatchEvent(new Event("change", { bubbles: true })); // war das Leeren schon gemeldet, auch das Zurückholen
    }

    // Maus über dem ✕: Hand als Zeiger, ✕ dunkler
    zeiger(e) {
      const el = e && e.pointerType === "mouse" && PebsLeeren.feld(e.target) && this.sichtbar(e.target, e) && this.imX(e.target, e)
        ? e.target : null;
      if (el === this.ueber) return;
      if (this.ueber) this.ueber.removeAttribute("data-pebs-x-ueber");
      this.ueber = el;
      if (el) el.setAttribute("data-pebs-x-ueber", "");
    }

    static stil() {
      const bild = (deckung) => `url("data:image/svg+xml,${encodeURIComponent(
        `<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'><circle cx='12' cy='12' r='10' fill='#7a7a7a' fill-opacity='${deckung}'/>`
        + "<path d='M8.2 8.2l7.6 7.6M15.8 8.2l-7.6 7.6' stroke='#fff' stroke-width='2.2' stroke-linecap='round'/></svg>")}")`;
      const v = '[data-pebs-x]:not([data-pebs-x="aus"]):not(:placeholder-shown):read-write';
      const zu = (z) => [`${v}:is(:focus, [data-pebs-x="suche"])${z}`];
      const ueber = (z) => [`${v}:hover${z}`];
      const regel = (sel, inhalt) => `${sel.join(", ")} { ${inhalt} }`;
      const an = `padding-right:30px !important; background-image:${bild(0.6)} !important; background-repeat:no-repeat !important;
        background-size:18px 18px !important; background-position:right 7px center !important; background-origin:padding-box !important;`;
      const eng = "padding-right:24px !important; background-size:15px 15px !important; background-position:right 5px center !important;";
      const oben = "background-position:right calc(7px + var(--pebs-x-rb, 0px)) top 7px !important;";
      const ohneDreher = "-webkit-appearance:none; appearance:none; margin:0;";
      return `
        ${regel(zu(""), an)}
        ${regel(zu("[data-pebs-x-eng]"), eng)}
        ${regel(zu("").map((s) => `textarea${s}`), oben)}
        ${regel(zu("[data-pebs-x-eng]").map((s) => `input[type="number"]${s}::-webkit-inner-spin-button`), ohneDreher)}
        @media (any-hover: hover) {
          ${regel(ueber(""), an)}
          ${regel(ueber("[data-pebs-x-eng]"), eng)}
          ${regel(ueber("").map((s) => `textarea${s}`), oben)}
          ${regel(ueber("[data-pebs-x-eng]").map((s) => `input[type="number"]${s}::-webkit-inner-spin-button`), ohneDreher)}
          ${v}[data-pebs-x-ueber] { cursor:pointer !important; background-image:${bild(0.9)} !important; }
        }
        textarea[data-pebs-x]:not([data-pebs-x="aus"]):read-write { padding-right:30px !important; }
        input[type="search"][data-pebs-x]:not([data-pebs-x="aus"])::-webkit-search-cancel-button { -webkit-appearance:none; appearance:none; display:none; }
      `;
    }
  }
  PebsLeeren.TYPEN = ["text", "search", "number", "email", "url", "tel", "password"];
  PebsLeeren.gebunden = new WeakMap();
  // ------------------------------------------------------------------ Ende „✕ zum Leeren“

  // ------------------------------------------------------------------ Markieren und kopieren (gleich in allen peBs-Karten)
  // Home Assistant sperrt im Dashboard das Markieren (hui-root: user-select:none). Der Baustein macht Texte und Zahlen der
  // Karte wieder markierbar (am Handy lange drücken, am Rechner ziehen oder doppelklicken); Knöpfe, Reiter und Schalter
  // bleiben ausgenommen. Solange etwas markiert oder ein Zettel offen ist, hält halten() das Neuzeichnen an und holt es
  // danach nach. Der Klick am Ende einer Markierung löst nichts aus. In Diagrammen öffnet ein Tipp auf einen Teil mit
  // data-tip (HTML) oder SVG-<title> einen Zettel mit den Werten: Er bleibt stehen, bis woanders getippt wird, lässt sich
  // markieren und kopiert mit „Kopieren“ alles. zeigen(html|{text}, ereignis, element[, behaelter]) öffnet ihn auch für eigene Tooltips.
  // Optionen: nurIn = nur diese Teile markierbar, tips = eigene Tooltips der Karte (bei offenem Zettel ausgeblendet),
  // aktionen = weitere Teile, die selbst etwas tun (dort kein Zettel), titel = auch der Hinweistext (title) von HTML-Teilen.
  class PebsMarkieren {
    constructor(wurzel, optionen = {}) {
      this.wurzel = wurzel;
      this.opt = optionen;
      this.wartet = new Map(); // aufgeschobenes Neuzeichnen, je Aufruf nur das letzte
      this.zettelEl = null;
      this.tippsBlatt = null;
      try {
        const blatt = new CSSStyleSheet();
        blatt.replaceSync(PebsMarkieren.stil(optionen));
        const neu = [blatt];
        if (optionen.tips) {
          this.tippsBlatt = new CSSStyleSheet();
          this.tippsBlatt.replaceSync(`${optionen.tips} { visibility:hidden !important; }`);
          this.tippsBlatt.disabled = true;
          neu.push(this.tippsBlatt);
        }
        wurzel.adoptedStyleSheets = [...(wurzel.adoptedStyleSheets || []), ...neu];
      } catch (e) {
        /* ältere Browser: ohne eigenen Stil */
      }
      if (!wurzel || typeof wurzel.addEventListener !== "function") return; // ohne echtes DOM (Tests)
      wurzel.addEventListener("pointerdown", (e) => this._runter(e), true);
      wurzel.addEventListener("click", (e) => this._klickVorher(e), true);
      wurzel.addEventListener("click", (e) => this._klickNachher(e));
      PebsMarkieren.global();
    }

    static stil(o) {
      return `${o.nurIn || ":host"} { -webkit-user-select:text; user-select:text; -webkit-touch-callout:default; }
      ${PebsMarkieren.NICHT_MARKIERBAR} { -webkit-user-select:none; user-select:none; }
      input, textarea, [contenteditable]:not([contenteditable="false"]) { -webkit-user-select:text; user-select:text; }
      .pebs-mk-zettel { position:absolute; z-index:30; box-sizing:border-box; min-width:130px; max-width:min(300px, calc(100% - 8px));
        padding:8px 10px 6px; border-radius:10px; border:1px solid var(--divider-color, #ddd); text-align:left; white-space:normal;
        background:var(--card-background-color, var(--ha-card-background, #fff)); color:var(--primary-text-color, #212121);
        box-shadow:0 4px 14px rgba(0,0,0,.22); font-size:.82rem; line-height:1.4; font-weight:normal; letter-spacing:normal;
        -webkit-user-select:text; user-select:text; pointer-events:auto; cursor:auto; }
      .pebs-mk-inhalt { overflow-wrap:anywhere; }
      .pebs-mk-inhalt.pebs-mk-text { white-space:pre-line; }
      .pebs-mk-leiste { display:flex; justify-content:flex-end; gap:6px; margin-top:6px; }
      .pebs-mk-zettel button { all:unset; display:inline-flex; align-items:center; box-sizing:border-box; padding:3px 10px; min-height:26px;
        border-radius:13px; border:1px solid var(--divider-color, #ddd); font:inherit; font-size:.78rem; line-height:1.2;
        color:var(--primary-color, #03a9f4); background:transparent; cursor:pointer; -webkit-user-select:none; user-select:none; }
      .pebs-mk-zettel button:focus-visible { outline:2px solid var(--primary-color, #03a9f4); outline-offset:1px; }
      .pebs-mk-zettel button.pebs-mk-zu { color:var(--secondary-text-color, #727272); }`;
    }

    // Markierter Text in dieser Karte?
    markiert() {
      let s = null;
      try {
        s = this.wurzel.getSelection ? this.wurzel.getSelection() : document.getSelection();
      } catch (e) {
        s = null;
      }
      if (!s || s.isCollapsed || !s.rangeCount || !String(s).trim()) return false;
      const drin = (n) => !!n && (n === this.wurzel.host || this.wurzel.contains(n));
      if (drin(s.anchorNode) || drin(s.focusNode)) return true;
      try {
        const r = s.getComposedRanges ? s.getComposedRanges({ shadowRoots: [this.wurzel] })[0] : null;
        return !!r && (drin(r.startContainer) || drin(r.endContainer));
      } catch (e) {
        return false;
      }
    }

    belegt() {
      if (this.zettelEl && !this.zettelEl.isConnected) this.zettelZu(false);
      return !!this.zettelEl || this.markiert();
    }

    // Am Anfang des Neuzeichnens: if (this._mk.halten(() => this._render())) return; – später kommt jeder Aufruf einmal dran
    halten(weiter) {
      if (!this.belegt()) return false;
      const k = String(weiter);
      this.wartet.delete(k);
      this.wartet.set(k, weiter);
      PebsMarkieren.wartende.add(this);
      return true;
    }

    nachholen() {
      if (PebsMarkieren.unten || this.belegt()) return;
      PebsMarkieren.wartende.delete(this);
      const alle = [...this.wartet.values()];
      this.wartet.clear();
      alle.forEach((f) => {
        try {
          f();
        } catch (e) {
          console.error(e);
        }
      });
    }

    // Knopf antippen beendet die Markierung, damit er wirkt; in Text tippen erledigt der Browser selbst
    _runter(e) {
      if (e.button || !this.markiert()) return;
      let weg = !!this.opt.nurIn;
      for (const el of e.composedPath()) {
        if (el === this.wurzel) break;
        if (!el || el.nodeType !== 1) continue;
        if (el.matches(PebsMarkieren.STEUERUNG)) {
          weg = true;
          break;
        }
        const st = getComputedStyle(el);
        const us = st.userSelect || st.webkitUserSelect;
        if (us && us !== "auto") {
          weg = us === "none";
          break;
        }
      }
      if (weg) {
        try {
          document.getSelection().removeAllRanges();
        } catch (e2) {
          /* nichts */
        }
      }
    }

    // Ende einer Markierung (ziehen, doppelt oder dreifach klicken): nicht auf- und zuklappen oder auswählen
    _klickVorher(e) {
      if (e.button || !this.markiert()) return;
      let zusammenfassung = false;
      for (const el of e.composedPath()) {
        if (el === this.wurzel) break;
        if (!el || el.nodeType !== 1) continue;
        if (el.matches(PebsMarkieren.STEUERUNG)) return;
        if (el.localName === "summary") zusammenfassung = true;
      }
      e.stopImmediatePropagation();
      e.stopPropagation();
      if (zusammenfassung) e.preventDefault();
    }

    _klickNachher(e) {
      if (e.button || this.markiert()) return;
      let quelle = null;
      for (const el of e.composedPath()) {
        if (el === this.wurzel) break;
        if (!el || el.nodeType !== 1) continue;
        if (el.classList.contains("pebs-mk-zettel") || el.matches(PebsMarkieren.AKTION)) return;
        if (this.opt.aktionen && el.matches(this.opt.aktionen)) return;
        if (!quelle) quelle = PebsMarkieren.quelle(el, this.opt.titel);
      }
      if (!quelle) return;
      // erst nach den Klick-Handlern der Karte: zeichnet sie dabei neu, war es eine Aktion – dann kein Zettel
      const pfad = e.composedPath();
      const ort = { clientX: e.clientX, clientY: e.clientY, composedPath: () => pfad };
      setTimeout(() => {
        if (quelle.el.isConnected && !this.markiert()) {
          this.zeigen(quelle.html != null ? quelle.html : { text: quelle.text }, ort, quelle.el);
        }
      }, 0);
    }

    static quelle(el, mitTitel) {
      const tip = el.getAttribute("data-tip");
      if (tip && tip.trim()) return { el, html: tip };
      if (typeof SVGElement !== "undefined" && el instanceof SVGElement) {
        const t = [...el.children].find((k) => k.localName === "title");
        const text = t ? t.textContent.trim() : "";
        if (text) return { el, text };
      }
      const titel = mitTitel ? (el.getAttribute("title") || "").trim() : "";
      return titel ? { el, text: titel } : null;
    }

    // Zettel mit den Werten (html: Text mit HTML der Karte, sonst { text }); behaelter: wohin (auch die Wurzel selbst)
    zeigen(inhaltWert, ereignis, el, behaelter) {
      this.zettelZu(false);
      const pfad = ereignis && ereignis.composedPath ? ereignis.composedPath() : [];
      // Kind ohne eigenes Schatten-DOM (dort würde der Zettel nicht gezeigt), sonst die Wurzel selbst
      const ohne = (x) => x && x.nodeType === 1 && !x.shadowRoot && !/^(style|link|script|template)$/.test(x.localName);
      behaelter = behaelter
        || pfad.find((x) => x && x.localName === "ha-card" && this.wurzel.contains(x))
        || (el && el.closest && el.closest("ha-card"))
        || this.wurzel.querySelector("ha-card")
        || [...this.wurzel.children].find(ohne)
        || this.wurzel;
      const mass = behaelter.host || behaelter; // an der Wurzel selbst: an der Karte messen
      const z = document.createElement("div");
      z.className = "pebs-mk-zettel";
      z.setAttribute("role", "dialog");
      z.setAttribute("aria-label", "Werte");
      z.innerHTML = '<div class="pebs-mk-inhalt"></div><div class="pebs-mk-leiste">'
        + '<button type="button" class="pebs-mk-kopieren">Kopieren</button>'
        + '<button type="button" class="pebs-mk-zu" title="Schließen" aria-label="Schließen">✕</button></div>';
      const inhalt = z.firstElementChild;
      if (typeof inhaltWert === "string") inhalt.innerHTML = inhaltWert;
      else {
        inhalt.textContent = (inhaltWert && inhaltWert.text) || "";
        inhalt.classList.add("pebs-mk-text");
      }
      z.querySelector(".pebs-mk-kopieren").addEventListener("click", async (ev) => {
        ev.stopPropagation();
        const k = ev.currentTarget;
        const ok = await PebsMarkieren.kopieren(inhalt.innerText.trim());
        k.textContent = ok ? "✓ Kopiert" : "✗ Nicht kopiert";
        clearTimeout(k._uhr);
        k._uhr = setTimeout(() => { k.textContent = "Kopieren"; }, 1800);
      });
      z.querySelector(".pebs-mk-zu").addEventListener("click", (ev) => {
        ev.stopPropagation();
        this.zettelZu();
      });
      if (getComputedStyle(mass).position === "static") mass.style.position = "relative";
      behaelter.appendChild(z);
      this.zettelEl = z;
      PebsMarkieren.offen.add(this);
      if (this.tippsBlatt) this.tippsBlatt.disabled = false;
      this._legen(z, mass, ereignis, el);
    }

    _legen(z, b, e, el) {
      const er = el && el.getBoundingClientRect ? el.getBoundingClientRect() : b.getBoundingClientRect();
      const x = e && e.clientX ? e.clientX : er.left + er.width / 2;
      const y = e && e.clientY ? e.clientY : er.top + er.height / 2;
      const br = b.getBoundingClientRect();
      const ox = br.left + b.clientLeft;
      const oy = br.top + b.clientTop;
      const zb = z.offsetWidth;
      const zh = z.offsetHeight;
      const bb = b.clientWidth;
      const bh = b.clientHeight;
      const links = Math.max(4, Math.min(x - ox - zb / 2, bb - zb - 4));
      let oben = y - oy + 16;
      if (oben + zh > bh - 4 && y - oy - zh - 16 >= 4) oben = y - oy - zh - 16;
      const st = getComputedStyle(b);
      const schneidet = st.overflowX !== "visible" || st.overflowY !== "visible";
      if (schneidet && (oben + zh > bh - 2 || oben < 2 || zb > bb - 8)) {
        // Karte zu klein und schneidet ab: über allem am Bildschirm festmachen
        z.style.position = "fixed";
        const fl = Math.max(4, Math.min(x - zb / 2, window.innerWidth - zb - 4));
        const fo = y + 16 + zh > window.innerHeight - 4 ? Math.max(4, y - zh - 16) : y + 16;
        z.style.left = `${fl}px`;
        z.style.top = `${fo}px`;
        const ist = z.getBoundingClientRect(); // ein Vorfahr mit transform verschiebt „fixed“ – ausgleichen
        z.style.left = `${2 * fl - ist.left}px`;
        z.style.top = `${2 * fo - ist.top}px`;
        return;
      }
      z.style.left = `${links}px`;
      z.style.top = `${oben}px`;
    }

    zettelZu(nachholen = true) {
      if (this.zettelEl) this.zettelEl.remove();
      this.zettelEl = null;
      PebsMarkieren.offen.delete(this);
      if (this.tippsBlatt) this.tippsBlatt.disabled = true;
      if (nachholen) PebsMarkieren.spaeter();
    }

    static async kopieren(text) {
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(text);
          return true;
        }
      } catch (e) {
        /* weiter mit dem alten Weg */
      }
      const feld = document.createElement("textarea");
      feld.value = text;
      feld.setAttribute("readonly", "");
      feld.style.cssText = "position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;";
      document.body.appendChild(feld);
      feld.select();
      let ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (e) {
        ok = false;
      }
      feld.remove();
      return ok;
    }

    static spaeter(ms = 150) {
      clearTimeout(PebsMarkieren.uhr);
      PebsMarkieren.uhr = setTimeout(() => [...PebsMarkieren.wartende].forEach((m) => m.nachholen()), ms);
    }

    static global() {
      if (PebsMarkieren.bereit || typeof document === "undefined" || typeof document.addEventListener !== "function") return;
      PebsMarkieren.bereit = true;
      document.addEventListener("selectionchange", () => PebsMarkieren.spaeter());
      window.addEventListener("pointerdown", (e) => {
        PebsMarkieren.unten = true;
        const pfad = e.composedPath();
        [...PebsMarkieren.offen].forEach((m) => {
          if (!pfad.includes(m.zettelEl)) m.zettelZu();
        });
        // Tipp außerhalb einer wartenden Karte beendet deren Markierung – wo nichts markierbar ist, hebt der Browser
        // sie sonst nicht auf und die Karte bliebe angehalten
        if (!e.button) {
          [...PebsMarkieren.wartende].forEach((m) => {
            if (!pfad.includes(m.wurzel.host) && m.markiert()) {
              try {
                document.getSelection().removeAllRanges();
              } catch (e2) {
                /* nichts */
              }
            }
          });
        }
      }, true);
      const hoch = () => {
        PebsMarkieren.unten = false;
        PebsMarkieren.spaeter(300);
      };
      window.addEventListener("pointerup", hoch, true);
      window.addEventListener("pointercancel", hoch, true);
      window.addEventListener("keydown", (e) => {
        if (e.key === "Escape") [...PebsMarkieren.offen].forEach((m) => m.zettelZu());
      }, true);
    }
  }
  PebsMarkieren.wartende = new Set();
  PebsMarkieren.offen = new Set();
  PebsMarkieren.unten = false;
  PebsMarkieren.LEER = { halten: () => false, zeigen() {}, zettelZu() {}, markiert: () => false };
  PebsMarkieren.STEUERUNG = "button, a[href], input, select, textarea, label, option, [role=tab], [role=link], [role=menuitem], "
    + "[role=option], [role=checkbox], [role=switch], [role=slider], [contenteditable]:not([contenteditable=false]), ha-icon-button, "
    + "ha-button, mwc-button, ha-switch, ha-checkbox, ha-radio, ha-select, ha-textfield, ha-slider, ha-formfield";
  PebsMarkieren.AKTION = `${PebsMarkieren.STEUERUNG}, summary, [role=button], [data-aktion], [data-action], [data-a], [data-tab], [data-pick], [onclick]`;
  PebsMarkieren.NICHT_MARKIERBAR = "button, label, select, option, [role=tab], [role=switch], [role=checkbox], [draggable=true], "
    + "ha-icon, ha-svg-icon, ha-state-icon, ha-icon-button, ha-button, mwc-button, ha-switch, ha-checkbox, ha-radio, ha-slider, ha-select";
  // ------------------------------------------------------------------ Ende „Markieren und kopieren“

  // ------------------------------------------------------------------ Weitergeben (gleich in allen peBs-Karten)
  // Unter jeder Einschätzung und jedem Eintrag – Befunden, Hinweisen, Empfehlungen, Fristen, Buchungen, Antworten von
  // Claude … – stehen vier Knöpfe: „Kopieren“ legt Titel und Text in die Zwischenablage (auch ohne HTTPS). „Teilen“ schickt
  // sie an eine App: in der Android-App von Home Assistant über die Android-Auswahl „Teilen mit …“ (ein intent:-Link, den
  // die App an Android weiterreicht), im Browser mit HTTPS über die Teilen-Funktion des Systems, sonst wird kopiert.
  // „Als Aufgabe“ öffnet das Formular „Neue Aufgabe“ von peBs Familienaufgaben vorausgefüllt über der Seite (ohne
  // Familienaufgaben fehlt der Knopf). „Claude fragen“ schickt eine Frage samt Text des Eintrags an den peBs Assistenten
  // (Dienst frage); dieselbe Claude-Aufgabe, die dort die Dokumente auswertet, beantwortet sie. Frage, Stand und Antwort
  // stehen danach unter dem Eintrag (Websocket pebs_assistent/fragen) – die Antwort wieder mit Kopieren, Teilen, Als
  // Aufgabe. Unter der letzten Antwort steht „Antworten“: Das Feld öffnet sich genau dort, die Antwort geht mit
  // antwort_auf als weitere Frage zum selben Eintrag (Assistent ab 1.68.0). Mit erledigen = { domain, ziel, was } – nur
  // bei Einträgen, die sich abhaken lassen, z. B. offenen Hinweisen – darf Claude den Eintrag abhaken, wenn die Frage
  // sagt, dass er erledigt ist: Der Assistent ruft dann <domain>.eintrag_erledigt auf (ziel, auftrag, grund, antwort →
  // ok, text, ziele); das Ergebnis steht unter der Antwort, mit „Rückgängig“ (Dienst auftrag, aktion erledigt_zurueck).
  // Angelegte Aufgaben merkt sich peBs Familienaufgaben (ab 1.13.0, Feld „verweis“ = Schlüssel des Eintrags,
  // Dienst verweise): Unter dem Eintrag steht dann auf jedem Gerät „Als Aufgabe angelegt: …“ mit Link, erledigte mit
  // „erledigt“, gelöschte nicht mehr (bei älteren Fassungen nur auf dem Gerät, das sie angelegt hat).
  // Karte: PebsWeitergeben.knoepfe(this, { id, titel, text, quelle, tags, aufgabe, notiz, kopieren, betreff, frist,
  // geplant, fragen, dom }[, { klasse, kompakt }]) gibt die Leiste als HTML zurück – id = fester Schlüssel des Eintrags
  // (sonst der Titel), quelle = Name der Integration, aufgabe = Titel der Aufgabe (sonst titel), notiz = Notiz der Aufgabe
  // (sonst Titel, Text und Herkunft), kopieren = nur dieser Text beim Kopieren, frist bzw. geplant = Frist bzw. Termin der
  // Aufgabe (JJJJ-MM-TT; vergangene Daten bleiben leer), fragen: false = ohne „Claude fragen“ (z. B. wo die Karte eigene
  // Rückfragen hat), dom: true bzw. ein CSS-Selektor = den Text erst beim Tippen aus dem umgebenden Bereich lesen (was
  // dort zu sehen ist, ohne Knöpfe und Eingabefelder) – für Abschnitte, deren Text sich schwer zusammensetzen lässt.
  // Klicks und Eingaben fängt der Baustein selbst an this.shadowRoot ab, in der Erfassungsphase – so klappt ein
  // umgebender Klick-Bereich nichts auf oder zu. PebsWeitergeben.text(...teile) setzt Zeilen ohne leere Teile zusammen.
  class PebsWeitergeben {
    static knoepfe(karte, e, opt = {}) {
      if (!karte || !e || !(e.titel || e.text)) return "";
      const k = PebsWeitergeben.schluessel(e);
      PebsWeitergeben.ablegen(karte, k, e);
      PebsWeitergeben.binden(karte);
      if (!PebsWeitergeben.karten) PebsWeitergeben.karten = new Set();
      PebsWeitergeben.karten.add(karte);
      PebsWeitergeben.verweiseLaden(karte);
      const esc = PebsWeitergeben.esc;
      const knopf = (art, icon, text, hinweis) => `<button type="button" class="pebs-wg-knopf" data-pebs-wg="${art}" data-pebs-wg-k="${k}" title="${esc(hinweis)}"><ha-icon icon="${icon}"></ha-icon><span>${text}</span></button>`;
      const fragen = PebsWeitergeben.fragenDa(karte, e);
      if (fragen) PebsWeitergeben.fragenLaden(karte, e.quelle);
      const klassen = ["pebs-wg", opt.klasse || "", opt.kompakt ? "pebs-wg-kompakt" : ""].filter(Boolean).join(" ");
      return `<div class="${esc(klassen)}" data-pebs-wg-leiste="${k}">`
        + knopf("kopieren", "mdi:content-copy", "Kopieren", "Text in die Zwischenablage kopieren")
        + knopf("teilen", "mdi:share-variant", "Teilen", "An eine App senden, z. B. WhatsApp oder E-Mail")
        + (PebsWeitergeben.aufgabenDa(karte) ? knopf("aufgabe", "mdi:clipboard-plus-outline", "Als Aufgabe", "Als Aufgabe in peBs Familienaufgaben anlegen – das Formular öffnet sich vorausgefüllt") : "")
        + (fragen ? knopf("fragen", "mdi:chat-question-outline", "Claude fragen", "Frage zu diesem Eintrag an Claude – die Antwort erscheint hier") : "")
        + `<div class="pebs-wg-unten" data-pebs-wg-unten="${k}">${PebsWeitergeben.untenHtml(karte, k, e)}</div></div>`;
    }

    // Zeilen zusammensetzen: leere Teile fallen weg, Listen werden aufgelöst
    static text(...teile) {
      return teile.flat(3).map((t) => (t === null || t === undefined || t === false ? "" : String(t).trim())).filter(Boolean).join("\n");
    }

    static schluessel(e) {
      const s = `${e.quelle || ""}|${e.id || e.titel || e.text || ""}`;
      let h = 0x811c9dc5;
      for (let i = 0; i < s.length; i += 1) {
        h ^= s.charCodeAt(i);
        h = Math.imul(h, 0x01000193) >>> 0;
      }
      return `w${h.toString(36)}`;
    }

    static ablegen(karte, k, e) {
      if (!karte.__pebsWg) karte.__pebsWg = new Map();
      const m = karte.__pebsWg;
      m.delete(k);
      m.set(k, e);
      if (m.size > 800) [...m.keys()].slice(0, 400).forEach((alt) => m.delete(alt));
    }

    static binden(karte) {
      const w = karte.shadowRoot;
      if (!w || typeof w.addEventListener !== "function") return;
      if (!w.__pebsWgBlatt) {
        try {
          w.__pebsWgBlatt = new CSSStyleSheet();
          w.__pebsWgBlatt.replaceSync(PebsWeitergeben.STIL);
        } catch (x) {
          w.__pebsWgBlatt = "ohne"; // ältere Browser: ohne eigenen Stil
        }
      }
      // Setzt eine Karte ihre Stile später neu, den eigenen wieder dazunehmen
      if (w.__pebsWgBlatt !== "ohne" && Array.isArray(w.adoptedStyleSheets) && !w.adoptedStyleSheets.includes(w.__pebsWgBlatt)) {
        try {
          w.adoptedStyleSheets = [...w.adoptedStyleSheets, w.__pebsWgBlatt];
        } catch (x) {
          /* ohne eigenen Stil */
        }
      }
      if (w.__pebsWgAn) return;
      w.__pebsWgAn = true;
      w.addEventListener("click", (ev) => {
        const el = ev.target && ev.target.closest ? ev.target.closest("[data-pebs-wg]") : null;
        if (el) {
          ev.preventDefault();
          ev.stopPropagation();
          PebsWeitergeben.klick(karte, el);
        } else if (ev.target && ev.target.closest && ev.target.closest(".pebs-wg-form")) {
          ev.stopPropagation(); // Tipp ins Frage-Feld: nichts auf- oder zuklappen
        }
      }, true);
      // Eingaben im Frage-Feld merken (übersteht das Neuzeichnen der Karte) und nicht an die Karte weitergeben
      const eingabe = (ev) => {
        const el = ev.target;
        if (!el || !el.dataset || !el.dataset.pebsWgFeld) return;
        ev.stopPropagation();
        const f = karte.__pebsWgFrage;
        if (f) f[el.dataset.pebsWgFeld] = el.value;
        PebsWeitergeben.schreibmarke(karte, el);
      };
      w.addEventListener("input", eingabe, true);
      w.addEventListener("change", eingabe, true);
      w.addEventListener("keydown", (ev) => {
        if (ev.target && ev.target.dataset && ev.target.dataset.pebsWgFeld) ev.stopPropagation();
      }, true);
      ["focusin", "keyup", "pointerup"].forEach((art) => w.addEventListener(art, (ev) => PebsWeitergeben.schreibmarke(karte, ev.target), true));
      // Verlässt man das Frage-Feld selbst (es ist danach noch da), bleibt es beim Neuzeichnen unausgewählt
      w.addEventListener("focusout", (ev) => {
        const el = ev.target;
        if (!el || !el.dataset || el.dataset.pebsWgFeld !== "text") return;
        setTimeout(() => {
          const f = karte.__pebsWgFrage;
          if (f && el.isConnected && w.activeElement !== el) f.tippt = 0;
        }, 0);
      }, true);
      // Zeichnet die Karte neu, während im Frage-Feld getippt wird: Feld wieder auswählen, Schreibmarke an dieselbe Stelle
      if (!w.__pebsWgBeobachter && typeof MutationObserver === "function") {
        w.__pebsWgBeobachter = new MutationObserver(() => {
          const f = karte.__pebsWgFrage;
          if (!f || !f.tippt || Date.now() - f.tippt > 300000) return;
          const feld = w.querySelector(`[data-pebs-wg-unten="${f.k}"] textarea`);
          if (!feld || w.activeElement === feld || (w.activeElement && w.activeElement !== feld)) return;
          const pos = Math.min(typeof f.pos === "number" ? f.pos : feld.value.length, feld.value.length);
          try {
            feld.focus({ preventScroll: true }); // löst „focusin“ aus und würde die Stelle überschreiben – daher vorher gemerkt
            feld.setSelectionRange(pos, pos);
            f.pos = pos;
          } catch (x) {
            /* Feld nicht auswählbar */
          }
        });
        w.__pebsWgBeobachter.observe(w, { childList: true, subtree: true });
      }
    }

    // Merkt, dass im Frage-Feld getippt wird, und wo die Schreibmarke steht
    static schreibmarke(karte, el) {
      if (!el || !el.dataset || el.dataset.pebsWgFeld !== "text") return;
      const f = karte.__pebsWgFrage;
      if (!f) return;
      f.tippt = Date.now();
      if (typeof el.selectionStart === "number") f.pos = el.selectionStart;
    }

    static async klick(karte, el) {
      const art = el.dataset.pebsWg;
      if (art === "oeffnen") {
        PebsWeitergeben.navigieren(el.getAttribute("href"));
        return;
      }
      if (el.disabled) return;
      const k = el.dataset.pebsWgK;
      const e = karte.__pebsWg && karte.__pebsWg.get(k);
      if (art === "frage-weg") {
        await PebsWeitergeben.frageWeg(karte, el);
        return;
      }
      if (art === "erledigt-zurueck") {
        await PebsWeitergeben.erledigtZurueck(karte, el);
        return;
      }
      if (!e) return;
      if (e.dom) {
        e.text = PebsWeitergeben.bereichText(el, e);
        if (e.text.startsWith(`${e.titel}\n`)) e.text = e.text.slice(e.titel.length + 1);
      }
      if (art === "kopieren") {
        const ok = await PebsWeitergeben.kopieren(PebsWeitergeben.kopierText(e));
        PebsWeitergeben.meldung(karte, el, ok ? "Kopiert" : "Kopieren ging nicht", ok);
      } else if (art === "teilen") {
        await PebsWeitergeben.teilen(karte, el, e);
      } else if (art === "aufgabe") {
        await PebsWeitergeben.alsAufgabe(karte, el, e, k);
      } else if (art === "fragen") {
        PebsWeitergeben.fragenFormular(karte, k);
      } else if (art === "antworten") {
        PebsWeitergeben.fragenFormular(karte, k, el.dataset.pebsWgQ || "");
      } else if (art === "fragen-zu") {
        karte.__pebsWgFrage = null;
        PebsWeitergeben.aktualisieren(karte, k);
      } else if (art === "senden") {
        await PebsWeitergeben.fragenSenden(karte, el, e, k);
      }
    }

    // Sichtbarer Text des Bereichs um die Leiste (ohne Knöpfe, Felder, Symbole und Erklärungen)
    static bereichText(el, e) {
      const leiste = el && el.closest ? el.closest("[data-pebs-wg-leiste]") : null;
      if (!leiste) return e.text || "";
      const wurzel = (typeof e.dom === "string" && leiste.closest(e.dom)) || leiste.parentElement;
      return PebsWeitergeben.domText(wurzel);
    }

    static domText(wurzel) {
      if (!wurzel) return "";
      const BLOCK = /^(DIV|P|LI|TR|H[1-6]|SECTION|TABLE|THEAD|TBODY|UL|OL|DL|DT|DD|DETAILS|SUMMARY|FIGURE|ARTICLE|HEADER|FOOTER|BLOCKQUOTE|PRE|HA-CARD)$/;
      const WEG = /^(BUTTON|SELECT|OPTION|INPUT|TEXTAREA|SCRIPT|STYLE|SVG|HA-ICON|DATALIST|TEMPLATE|CANVAS|IMG)$/;
      // Anzeigeart laut Stil: Ausgeblendetes fällt weg; Kästchen in der Zeile (Chips, Marken) bekommen Abstand
      const anzeige = (n) => {
        try {
          return typeof getComputedStyle === "function" && n.isConnected ? getComputedStyle(n).display || "" : "";
        } catch (_) {
          return "";
        }
      };
      let aus = "";
      const gehe = (n) => {
        if (n.nodeType === 3) {
          aus += n.nodeValue.replace(/\s+/g, " ");
          return;
        }
        if (n.nodeType !== 1) return;
        const t = String(n.tagName).toUpperCase();
        const kl = n.classList;
        if (WEG.test(t) || (kl && (kl.contains("pebs-wg") || kl.contains("pebs-hilfe") || kl.contains("pebs-mk-zettel")))) return;
        if (t === "BR") {
          aus += "\n";
          return;
        }
        const d = n === wurzel ? "" : anzeige(n);
        if (d === "none") return;
        const block = BLOCK.test(t);
        const kaestchen = !block && d !== "" && d !== "inline" && d !== "contents" && !/^table-/.test(d);
        if (block) aus += "\n";
        else if (kaestchen) aus += " ";
        if (t === "DETAILS" && !n.open) {
          const kopf = [...n.children].find((c) => String(c.tagName).toUpperCase() === "SUMMARY");
          if (kopf) gehe(kopf);
          aus += "\n";
          return;
        }
        n.childNodes.forEach(gehe);
        if (t === "TH") aus += ": ";
        else if (t === "TD") aus += "  ";
        if (block) aus += "\n";
        else if (kaestchen) aus += " ";
      };
      gehe(wurzel);
      return aus.split("\n").map((z) => z.replace(/[ \t]+/g, " ").trim()).filter(Boolean).join("\n");
    }

    static kopierText(e) {
      if (e.kopieren !== undefined && e.kopieren !== null) return String(e.kopieren);
      return [e.titel, e.text].map((x) => String(x || "").trim()).filter(Boolean).join("\n\n");
    }

    static teilText(e) {
      const teile = [e.titel, e.text].map((x) => String(x || "").trim()).filter(Boolean);
      if (e.quelle) teile.push(`– aus ${e.quelle} (Home Assistant)`);
      return teile.join("\n\n");
    }

    static kuerzen(t, n) {
      const x = String(t || "").trim();
      return x.length <= n ? x : `${x.slice(0, n - 1).trimEnd()}…`;
    }

    // Zwischenablage – ohne HTTPS (lokale Adresse, VPN) gibt es navigator.clipboard nicht, dann über ein Textfeld
    static async kopieren(text) {
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(text);
          return true;
        }
      } catch (x) {
        /* weiter mit dem alten Weg */
      }
      const feld = document.createElement("textarea");
      feld.value = text;
      feld.setAttribute("readonly", "");
      feld.style.cssText = "position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;";
      document.body.appendChild(feld);
      feld.select();
      try {
        feld.setSelectionRange(0, text.length);
      } catch (x) {
        /* nicht überall nötig */
      }
      let ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (x) {
        ok = false;
      }
      feld.remove();
      return ok;
    }

    // Android-App von Home Assistant (WebView mit der Schnittstelle „externalApp“)
    static androidApp() {
      const ua = (typeof navigator !== "undefined" && navigator.userAgent) || "";
      return !!window.externalApp || (/Android/i.test(ua) && /Home ?Assistant\//i.test(ua));
    }

    // Die WebView der Android-App kennt navigator.share nicht – dort öffnet ein intent:-Link die Auswahl „Teilen mit …“
    static async teilen(karte, el, e) {
      const titel = e.betreff || e.titel || "";
      const text = PebsWeitergeben.teilText(e);
      if (PebsWeitergeben.androidApp()) {
        const k = encodeURIComponent;
        window.location.href = `intent:#Intent;action=android.intent.action.SEND;type=text/plain;S.android.intent.extra.SUBJECT=${k(titel)};S.android.intent.extra.TEXT=${k(text)};end`;
        return;
      }
      if (navigator.share) {
        try {
          await navigator.share({ title: titel, text });
          return;
        } catch (err) {
          if (err && err.name === "AbortError") return; // Auswahl geschlossen
        }
      }
      const ok = await PebsWeitergeben.kopieren(text);
      PebsWeitergeben.meldung(karte, el, ok ? "Kopiert – in der App einfügen" : "Teilen geht hier nicht", ok);
    }

    static aufgabenDa(karte) {
      const h = karte && karte._hass;
      return !!((h && h.services && h.services.familienaufgaben)
        || (typeof customElements !== "undefined" && customElements.get(PebsWeitergeben.FA_KARTE)));
    }

    // Sprunglink zur Aufgabe auf der Seite mit der Karte von peBs Familienaufgaben (Option „Link“ der Integration)
    static faLink(hass, id) {
      const st = (hass && hass.states) || {};
      let s = st["sensor.familienaufgaben"];
      if (!s) {
        const n = Object.keys(st).find((x) => x.startsWith("sensor.familienaufgaben") && "in_planung" in ((st[x] && st[x].attributes) || {}));
        s = n ? st[n] : null;
      }
      const basis = (s && s.attributes && s.attributes.link) || "/familienaufgaben";
      return `${basis}${basis.includes("?") ? "&" : "?"}aufgabe=${encodeURIComponent(id)}`;
    }

    // Formular von peBs Familienaufgaben vorausgefüllt über dieser Seite (ab Familienaufgaben 1.10.0); ältere Fassungen
    // legen nach Rückfrage direkt an. Abbrechen, Schließen oder die Zurück-Taste legen nichts an.
    static async alsAufgabe(karte, el, e, k) {
      const hass = karte._hass;
      const vorlage = {
        titel: PebsWeitergeben.kuerzen(String(e.aufgabe || e.titel || e.text || "").replace(/\s+/g, " "), 120),
        notiz: PebsWeitergeben.kuerzen(e.notiz || PebsWeitergeben.teilText(e), 5000),
        tags: Array.isArray(e.tags) ? e.tags : e.tags ? [e.tags] : [],
        quelle: e.quelle || "",
        verweis: k,
      };
      const tag = (x) => (/^\d{4}-\d{2}-\d{2}$/.test(String(x || "")) ? String(x) : "");
      if (tag(e.frist)) vorlage.frist = tag(e.frist);
      if (tag(e.geplant)) vorlage.geplant = tag(e.geplant);
      const K = typeof customElements !== "undefined" ? customElements.get(PebsWeitergeben.FA_KARTE) : null;
      let r = null;
      el.disabled = true;
      try {
        if (K && typeof K.neueAufgabe === "function") {
          r = await K.neueAufgabe(hass, vorlage); // null = abgebrochen
        } else if (hass && hass.services && hass.services.familienaufgaben && hass.services.familienaufgaben.speichern) {
          // eslint-disable-next-line no-alert
          if (!confirm(`Aufgabe „${vorlage.titel}“ in peBs Familienaufgaben anlegen?`)) return;
          const aufgabe = { titel: vorlage.titel, notiz: vorlage.notiz, tags: vorlage.tags, verweis: k };
          if (vorlage.frist && vorlage.frist >= PebsWeitergeben.heute()) aufgabe.frist = vorlage.frist;
          if (vorlage.geplant && vorlage.geplant >= PebsWeitergeben.heute()) aufgabe.geplant = vorlage.geplant;
          const w = await hass.callWS({ type: "call_service", domain: "familienaufgaben", service: "speichern", service_data: { aufgabe }, return_response: true });
          const a = (w && w.response) || {};
          if (!a.ok || !a.aufgabe) throw new Error(a.fehler || "Speichern ging nicht.");
          r = { id: a.aufgabe.id, titel: a.aufgabe.titel };
          PebsWeitergeben.meldung(karte, el, "Aufgabe angelegt", true);
        } else {
          PebsWeitergeben.meldung(karte, el, "peBs Familienaufgaben fehlt", false);
        }
      } catch (err) {
        PebsWeitergeben.meldung(karte, el, `Ging nicht: ${(err && err.message) || err}`, false);
      } finally {
        el.disabled = false;
      }
      if (r && r.id) {
        const mitVerweis = !!(hass && hass.services && hass.services.familienaufgaben && hass.services.familienaufgaben.verweise);
        PebsWeitergeben.merken(k, { id: r.id, titel: r.titel || vorlage.titel, link: r.link || PebsWeitergeben.faLink(hass, r.id), verweis: mitVerweis });
        PebsWeitergeben.aktualisieren(karte, k);
        PebsWeitergeben.verweiseLaden(karte, true);
      }
    }

    static heute() {
      const d = new Date();
      return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    }

    // Angelegte Aufgaben aus peBs Familienaufgaben (ab 1.13.0): Verweis → { id, titel, status, link } – für alle Karten
    // der Seite zusammen, höchstens einmal je Minute (sofort = nach dem Anlegen); ohne den Dienst bleibt es beim Gerät
    static async verweiseLaden(karte, sofort = false) {
      const hass = karte && karte._hass;
      if (!hass || !hass.services || !hass.services.familienaufgaben || !hass.services.familienaufgaben.verweise) return;
      if (typeof hass.callWS !== "function") return;
      const s = PebsWeitergeben.server || (PebsWeitergeben.server = { zeit: 0, laeuft: null, liste: null });
      if (s.laeuft) {
        if (!sofort) return;
        await s.laeuft;
      }
      if (!sofort && Date.now() - s.zeit < 60000) return;
      const start = Date.now();
      s.zeit = start;
      s.laeuft = (async () => {
        try {
          const w = await hass.callWS({ type: "call_service", domain: "familienaufgaben", service: "verweise", service_data: {}, return_response: true });
          const v = w && w.response && w.response.verweise;
          if (v && typeof v === "object") {
            s.liste = v;
            s.stand = start;
          }
        } catch (x) {
          /* ohne Liste: nur, was dieses Gerät sich gemerkt hat */
        }
      })();
      await s.laeuft;
      s.laeuft = null;
      for (const kk of [...(PebsWeitergeben.karten || [])]) {
        if (!kk.isConnected) PebsWeitergeben.karten.delete(kk);
        else if (kk.shadowRoot && typeof kk.shadowRoot.querySelectorAll === "function") {
          kk.shadowRoot.querySelectorAll("[data-pebs-wg-unten]").forEach((u) => PebsWeitergeben.angelegtZeigen(kk, u.dataset.pebsWgUnten));
        }
      }
    }

    // Aufgabe zu einem Eintrag: aus peBs Familienaufgaben (jedes Gerät), sonst was sich dieses Gerät gemerkt hat
    static angelegt(k) {
      const liste = PebsWeitergeben.server && PebsWeitergeben.server.liste;
      const a = liste && liste[k];
      if (a && a.id) return { id: a.id, titel: a.titel, link: a.link, erledigt: a.status === "erledigt" };
      const g = PebsWeitergeben.gemerkt()[k] || null;
      // mit Verweis angelegt, laut der Liste (geholt nach dem Anlegen) aber nicht mehr da: inzwischen gelöscht
      if (g && (g.verweis || g.server) && liste && (PebsWeitergeben.server.stand || 0) > (g.zeit || 0)) return null;
      return g;
    }

    static angelegtHtml(k) {
      const a = PebsWeitergeben.angelegt(k);
      if (!a || !a.link) return "";
      const esc = PebsWeitergeben.esc;
      return `<span class="pebs-wg-angelegt"><ha-icon icon="mdi:clipboard-check-outline"></ha-icon><span>Als Aufgabe angelegt: <a href="${esc(a.link)}" data-pebs-wg="oeffnen" title="In peBs Familienaufgaben öffnen">${esc(a.titel || "öffnen")}</a>${a.erledigt ? " · erledigt" : ""}</span></span>`;
    }

    // Nur den Hinweis „Als Aufgabe angelegt“ unter einer Leiste erneuern (das Frage-Feld bleibt, wie es ist)
    static angelegtZeigen(karte, k) {
      const w = karte.shadowRoot;
      if (!w || typeof w.querySelectorAll !== "function") return;
      const neu = PebsWeitergeben.angelegtHtml(k);
      w.querySelectorAll(`[data-pebs-wg-unten="${k}"]`).forEach((u) => {
        const alt = u.querySelector(".pebs-wg-angelegt");
        if ((alt ? alt.outerHTML : "") === neu) return;
        if (alt) alt.remove();
        if (neu) u.insertAdjacentHTML("afterbegin", neu);
      });
    }

    // Angelegte Aufgaben je Eintrag auf diesem Gerät (Browser bzw. App) – peBs Familienaufgaben gleicht den Speicher ab,
    // daher nach 20 Sekunden neu lesen
    static gemerkt() {
      if (!PebsWeitergeben.liste || Date.now() - (PebsWeitergeben.listeZeit || 0) > 20000) {
        PebsWeitergeben.listeZeit = Date.now();
        let d = {};
        try {
          d = JSON.parse(window.localStorage.getItem(PebsWeitergeben.SPEICHER) || "{}") || {};
        } catch (x) {
          d = {};
        }
        PebsWeitergeben.liste = d && typeof d === "object" ? d : {};
      }
      return PebsWeitergeben.liste;
    }

    static merken(k, a) {
      PebsWeitergeben.liste = null; // andere Karten haben vielleicht inzwischen etwas gemerkt
      const d = PebsWeitergeben.gemerkt();
      d[k] = { ...a, zeit: Date.now() };
      const alle = Object.entries(d);
      if (alle.length > 300) alle.sort((x, y) => (x[1].zeit || 0) - (y[1].zeit || 0)).slice(0, alle.length - 300).forEach(([n]) => delete d[n]);
      try {
        window.localStorage.setItem(PebsWeitergeben.SPEICHER, JSON.stringify(d));
      } catch (x) {
        /* ohne Speicher nur bis zum Neuladen */
      }
    }

    // Unter den Knöpfen: angelegte Aufgabe, Hinweis nach dem Senden, Frage-Feld, Fragen mit Antworten
    static untenHtml(karte, k, e) {
      const esc = PebsWeitergeben.esc;
      let html = PebsWeitergeben.angelegtHtml(k);
      if (!e || e.fragen === false) return html;
      const h = PebsWeitergeben.hinweise.get(k);
      if (h && Date.now() - h.zeit < 120000) html += `<div class="pebs-wg-klein">${esc(h.text)}</div>`;
      const f = karte.__pebsWgFrage;
      if (f && f.k === k && !f.auf) html += PebsWeitergeben.formularHtml(f, k, e); // „Antworten“: unter der Antwort
      return html + PebsWeitergeben.fragenHtml(karte, k, e);
    }

    // Nach einer Änderung nur die Teile unter den Knöpfen neu zeichnen (die Karte selbst bleibt, wie sie ist)
    static aktualisieren(karte, k) {
      const w = karte.shadowRoot;
      if (!w || typeof w.querySelectorAll !== "function") return;
      const e = karte.__pebsWg && karte.__pebsWg.get(k);
      w.querySelectorAll(`[data-pebs-wg-unten="${k}"]`).forEach((u) => {
        u.innerHTML = PebsWeitergeben.untenHtml(karte, k, e);
      });
    }

    // ---- Claude fragen (über den peBs Assistenten)

    static fragenDa(karte, e) {
      if (!e || e.fragen === false || !e.quelle) return false;
      const h = karte && karte._hass;
      if (!(h && h.services && h.services.pebs_assistent && h.services.pebs_assistent.frage)) return false;
      const c = PebsWeitergeben.fragenCache.get(e.quelle);
      return !(c && c.darf === false);
    }

    static fragenLaden(karte, herkunft, jetzt = false) {
      const hass = karte && karte._hass;
      if (!hass || typeof hass.callWS !== "function") return Promise.resolve();
      let c = PebsWeitergeben.fragenCache.get(herkunft);
      if (!c) {
        c = { zeit: 0, liste: [], darf: true, laedt: null, karten: new Set() };
        PebsWeitergeben.fragenCache.set(herkunft, c);
      }
      c.karten.add(karte);
      if (c.laedt) return c.laedt;
      if (!jetzt && Date.now() - c.zeit < 120000) return Promise.resolve();
      c.laedt = hass.callWS({ type: "pebs_assistent/fragen", herkunft }).then((r) => {
        c.liste = (r && r.fragen) || [];
        c.sofort = !!(r && r.sofort);
        c.naechster = (r && r.naechster_lauf) || "";
        c.darf = true;
      }).catch((err) => {
        if (err && (err.code === "unauthorized" || /unauthori/i.test(String(err.message || err.code || "")))) c.darf = false;
      }).finally(() => {
        c.zeit = Date.now();
        c.laedt = null;
        [...c.karten].forEach((kt) => {
          if (kt.isConnected === false) {
            c.karten.delete(kt);
            return;
          }
          (kt.__pebsWg ? [...kt.__pebsWg.entries()] : []).forEach(([k, e]) => {
            if (e.quelle === herkunft) PebsWeitergeben.aktualisieren(kt, k);
          });
        });
        // Offene Fragen: in einer Minute wieder nachsehen
        clearTimeout(c.uhr);
        if (c.karten.size && c.liste.some((f) => (f.auftraege || []).some((x) => PebsWeitergeben.OFFEN.includes(x.status)))) {
          c.uhr = setTimeout(() => {
            const kt = [...c.karten].find((x) => x.isConnected !== false);
            if (kt) PebsWeitergeben.fragenLaden(kt, herkunft, true);
          }, 60000);
        }
      });
      return c.laedt;
    }

    // auf = Kennung der Antwort von Claude, auf die man antwortet („Antworten“) – das Feld steht dann unter ihr
    static fragenFormular(karte, k, auf = "") {
      const alt = karte.__pebsWgFrage;
      karte.__pebsWgFrage = alt && alt.k === k && (alt.auf || "") === auf ? null : { k, text: "", wann: "sofort", auf };
      if (alt && alt.k !== k) PebsWeitergeben.aktualisieren(karte, alt.k);
      PebsWeitergeben.aktualisieren(karte, k);
      if (karte.__pebsWgFrage) {
        const feld = karte.shadowRoot && karte.shadowRoot.querySelector(`[data-pebs-wg-unten="${k}"] textarea`);
        if (feld) feld.focus();
      }
    }

    static formularHtml(f, k, e) {
      const esc = PebsWeitergeben.esc;
      const c = PebsWeitergeben.fragenCache.get(e.quelle) || {};
      const optionen = [["sofort", c.sofort === false ? "Sofort (ohne Token: beim nächsten Lauf)" : "Sofort"], ["stunden:1", "In 1 Stunde"],
        ["stunden:3", "In 3 Stunden"], ["morgen", "Morgen früh"], ["lauf", "Mit dem nächsten Lauf"]];
      const platz = f.auf ? "Deine Antwort – z. B. „Passt so, ist für mich in Ordnung“"
        : "Frage an Claude zu diesem Eintrag – z. B. „Was ist das?“ oder „Was soll ich tun?“";
      const abhaken = e.erledigen ? " Schreibst du, dass die Sache für dich erledigt oder in Ordnung ist, hakt Claude den Eintrag selbst ab – mit „Rückgängig“ darunter." : "";
      return `<div class="pebs-wg-form${f.auf ? " pebs-wg-antwort" : ""}"><textarea data-pebs-wg-feld="text" rows="2" placeholder="${esc(platz)}">${esc(f.text || "")}</textarea>`
        + `<div class="pebs-wg-zeile"><select data-pebs-wg-feld="wann">${optionen.map(([w, t]) => `<option value="${w}"${w === f.wann ? " selected" : ""}>${esc(t)}</option>`).join("")}</select>`
        + `<button type="button" class="pebs-wg-knopf" data-pebs-wg="senden" data-pebs-wg-k="${k}"><ha-icon icon="mdi:send"></ha-icon><span>Senden</span></button>`
        + `<button type="button" class="pebs-wg-knopf pebs-wg-leise" data-pebs-wg="fragen-zu" data-pebs-wg-k="${k}"><span>Abbrechen</span></button></div>`
        + `<div class="pebs-wg-klein">${f.auf ? "Claude sieht dazu seine Antwort darüber und den Text dieses Eintrags." : "Claude bekommt dazu den Text dieses Eintrags (wie bei „Kopieren“) und kann in peBs Kontoauszüge und Paperless nachsehen – nur lesend."}${abhaken} Beantwortet wird über die Claude-Aufgabe des peBs Assistenten.</div></div>`;
    }

    static async fragenSenden(karte, el, e, k) {
      const f = karte.__pebsWgFrage || {};
      const feld = karte.shadowRoot && karte.shadowRoot.querySelector(`[data-pebs-wg-unten="${k}"] textarea`);
      const text = String((feld && feld.value) || f.text || "").trim();
      if (!text) {
        PebsWeitergeben.meldung(karte, el, "Bitte eine Frage eingeben", false);
        return;
      }
      const [wann, stunden] = String(f.wann || "sofort").split(":");
      if (e.dom) e.text = PebsWeitergeben.bereichText(el, e);
      el.disabled = true;
      try {
        const r = await karte._hass.callWS({
          type: "call_service", domain: "pebs_assistent", service: "frage", return_response: true,
          service_data: {
            herkunft: e.quelle, schluessel: k, titel: PebsWeitergeben.kuerzen(e.titel || "", 160),
            kontext: PebsWeitergeben.kuerzen([e.titel, e.text].filter(Boolean).join("\n\n"), 4000), text, wann,
            ...(stunden ? { stunden: Number(stunden) } : {}), pfad: `${window.location.pathname}${window.location.search}`.slice(0, 300),
            ...(f.auf ? { antwort_auf: f.auf } : {}), ...(e.erledigen ? { erledigen: e.erledigen } : {}),
            ...(PebsWeitergeben.reiterVon(karte) ? { reiter: PebsWeitergeben.reiterVon(karte) } : {}),
          },
        });
        const a = (r && r.response) || {};
        if (!a.ok) throw new Error(a.fehler || "Senden ging nicht.");
        karte.__pebsWgFrage = null;
        PebsWeitergeben.hinweise.set(k, { text: a.hinweis || "Gesendet.", zeit: Date.now() });
        PebsWeitergeben.aktualisieren(karte, k);
        await PebsWeitergeben.fragenLaden(karte, e.quelle, true);
      } catch (err) {
        PebsWeitergeben.meldung(karte, el, `Ging nicht: ${(err && err.message) || err}`, false);
      } finally {
        el.disabled = false;
      }
    }

    // ---- Fragen an Claude zählen (orange Zahl am Eintrag, am Bereich und am Reiter)

    static reiterVon(karte) {
      try {
        const r = karte && typeof karte.pebsReiter === "function" ? karte.pebsReiter() : "";
        const t = String(r || "").trim();
        return /^[^\s<>"'`\\/?#&]{1,40}$/.test(t) ? t : "";
      } catch (x) {
        return "";
      }
    }

    static claudeWerte(karte) {
      const h = karte && karte._hass;
      const st = h && h.states && h.states[PebsWeitergeben.CLAUDE_SENSOR];
      return (st && st.attributes) || {};
    }

    static claudeOffen(karte, ...eintraege) {
      const s = PebsWeitergeben.claudeWerte(karte).claude_schluessel;
      if (!s || typeof s !== "object") return 0;
      return eintraege.flat(4).filter(Boolean).reduce((n, e) => {
        const k = typeof e === "string" ? e : PebsWeitergeben.schluessel(e);
        return n + (Number(s[k]) || 0);
      }, 0);
    }

    static claudeAnzahl(karte, quelle, ...ids) {
      return PebsWeitergeben.claudeOffen(karte, ids.flat(4).filter((id) => id !== undefined && id !== null && id !== "").map((id) => ({ id: String(id), quelle })));
    }

    static claudeJeReiter(karte, quelle, reiter = [], rest = reiter[0]) {
      const r = PebsWeitergeben.claudeWerte(karte).claude_reiter;
      const q = r && typeof r === "object" && r[quelle] && typeof r[quelle] === "object" ? r[quelle] : {};
      const aus = {};
      reiter.forEach((x) => { aus[x] = 0; });
      Object.entries(q).forEach(([x, n]) => {
        const ziel = Object.prototype.hasOwnProperty.call(aus, x) ? x : rest;
        if (ziel !== undefined) aus[ziel] = (aus[ziel] || 0) + (Number(n) || 0);
      });
      return aus;
    }

    static claudeReiter(karte, quelle, reiter) {
      const r = PebsWeitergeben.claudeWerte(karte).claude_reiter;
      const q = r && typeof r === "object" ? r[quelle] : null;
      if (!q || typeof q !== "object") return 0;
      if (reiter === undefined || reiter === null) return Object.values(q).reduce((n, x) => n + (Number(x) || 0), 0);
      return Number(q[String(reiter)]) || 0;
    }

    static claudeZahl(karte, n, opt = {}) {
      const z = Number(n) || 0;
      if (z <= 0) return "";
      if (karte) PebsWeitergeben.binden(karte);
      const titel = opt.titel || `${z === 1 ? "1 Frage" : `${z} Fragen`} an Claude – offen oder die Antwort noch nicht gesehen`;
      return `<span class="pebs-claude-zahl" title="${PebsWeitergeben.esc(titel)}"><ha-icon icon="mdi:chat-question-outline"></ha-icon>${z > 99 ? "99+" : z}</span>`;
    }

    static claudeNeu(karte, hass) {
      const st = hass && hass.states && hass.states[PebsWeitergeben.CLAUDE_SENSOR];
      if (!karte || karte.__pebsClaudeObj === st) return false;
      karte.__pebsClaudeObj = st;
      const a = (st && st.attributes) || {};
      const stand = JSON.stringify([a.claude_schluessel || null, a.claude_reiter || null]);
      const erst = karte.__pebsClaudeStand === undefined;
      if (karte.__pebsClaudeStand === stand) return false;
      karte.__pebsClaudeStand = stand;
      return !erst;
    }

    static zeitText(iso) {
      if (!iso) return "";
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return "";
      const heute = new Date();
      const uhr = d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
      if (d.toDateString() === heute.toDateString()) return `heute ${uhr}`;
      const morgen = new Date(heute.getTime() + 86400000);
      if (d.toDateString() === morgen.toDateString()) return `morgen ${uhr}`;
      return `${d.toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit" })} ${uhr}`;
    }

    static fragenHtml(karte, k, e) {
      const c = PebsWeitergeben.fragenCache.get(e.quelle);
      const f = c && (c.liste || []).find((x) => x.schluessel === k);
      if (!f || !(f.auftraege || []).length) return "";
      const esc = PebsWeitergeben.esc;
      const zt = PebsWeitergeben.zeitText;
      const lauf = `beim nächsten Lauf${c.naechster ? ` (${zt(c.naechster)})` : ""}`;
      const liste = f.auftraege.slice(-5);
      const offenesFeld = karte.__pebsWgFrage && karte.__pebsWgFrage.k === k ? karte.__pebsWgFrage : null;
      return liste.map((x, i) => {
        const stand = {
          geplant: `geplant für ${zt(x.faellig)}`,
          faellig: x.wann === "lauf" || !c.sofort ? `kommt ${lauf} dran` : "Claude wird gestartet …",
          laeuft: `Claude arbeitet daran${x.gestartet ? ` (seit ${zt(x.gestartet)})` : ""}`,
          beantwortet: `beantwortet ${zt(x.beantwortet)}`,
          abgebrochen: "abgebrochen",
          fehler: x.fehler || "nicht beantwortet",
        }[x.status] || x.status;
        const neu = x.status === "beantwortet" && (!x.gelesen || PebsWeitergeben.neuGezeigt.has(x.id));
        if (x.status === "beantwortet" && !x.gelesen && !PebsWeitergeben.neuGezeigt.has(x.id)) {
          PebsWeitergeben.neuGezeigt.add(x.id);
          karte._hass.callWS({ type: "call_service", domain: "pebs_assistent", service: "auftrag", service_data: { aktion: "gelesen", auftrag: x.id } }).catch(() => {});
        }
        const offen = PebsWeitergeben.OFFEN.includes(x.status);
        let html = `<div class="pebs-wg-auftrag${neu ? " pebs-wg-neu" : ""}"><div class="pebs-wg-q"><ha-icon icon="mdi:account-question-outline"></ha-icon><div><div class="pebs-wg-text">${esc(x.text)}</div><div class="pebs-wg-klein">${esc(stand)}${neu ? " · <b>neu</b>" : ""}</div></div></div>`;
        if (x.antwort) {
          const quellen = (x.quellen || []).map((q) => q.titel || (q.paperless_id ? `Paperless #${q.paperless_id}` : "")).filter(Boolean);
          const wg = PebsWeitergeben.knoepfe(karte, {
            id: `antwort:${x.id}`, titel: `Antwort von Claude: ${e.titel || ""}`, fragen: false, quelle: e.quelle, tags: e.tags,
            aufgabe: `${e.titel || ""}: ${String(x.text || "").split("\n")[0]}`, kopieren: x.antwort,
            text: [`Frage (${zt(x.erstellt)}):\n${x.text}`, `Antwort von Claude (${zt(x.beantwortet)}):\n${x.antwort}`, x.erledigt && x.erledigt.ok && !x.erledigt.zurueck ? `Von Claude abgehakt: ${x.erledigt.text}` : "", quellen.length ? `Quellen:\n${quellen.map((q) => `• ${q}`).join("\n")}` : "", `Zum Eintrag:\n${e.text || ""}`].filter(Boolean).join("\n\n"),
          }, { kompakt: true });
          html += `<div class="pebs-wg-a"><ha-icon icon="mdi:robot-outline"></ha-icon><div><div class="pebs-wg-text">${esc(x.antwort)}</div>${quellen.length ? `<div class="pebs-wg-klein">Quellen: ${esc(quellen.join(" · "))}</div>` : ""}${PebsWeitergeben.erledigtHtml(k, x)}${wg}</div></div>`;
        }
        // „Antworten“ nur unter der letzten Antwort – das Feld öffnet sich direkt darunter
        const antworten = i === liste.length - 1 && x.status === "beantwortet" ? `<button type="button" class="pebs-wg-knopf" data-pebs-wg="antworten" data-pebs-wg-k="${k}" data-pebs-wg-q="${esc(x.id)}" title="Claude auf diese Antwort antworten – direkt hier"><ha-icon icon="mdi:reply-outline"></ha-icon><span>Antworten</span></button>` : "";
        html += `<div class="pebs-wg-zeile">${antworten}<button type="button" class="pebs-wg-knopf pebs-wg-leise" data-pebs-wg="frage-weg" data-pebs-wg-k="${k}" data-pebs-wg-q="${esc(x.id)}" data-pebs-wg-aktion="${offen ? "abbrechen" : "entfernen"}"><span>${offen ? "Abbrechen" : "Entfernen"}</span></button></div>`;
        if (offenesFeld && offenesFeld.auf === x.id) html += PebsWeitergeben.formularHtml(offenesFeld, k, e);
        return `${html}</div>`;
      }).join("");
    }

    static async frageWeg(karte, el) {
      const k = el.dataset.pebsWgK;
      const e = karte.__pebsWg && karte.__pebsWg.get(k);
      el.disabled = true;
      try {
        await karte._hass.callWS({ type: "call_service", domain: "pebs_assistent", service: "auftrag", return_response: true, service_data: { aktion: el.dataset.pebsWgAktion, auftrag: el.dataset.pebsWgQ } });
      } catch (err) {
        PebsWeitergeben.meldung(karte, el, `Ging nicht: ${(err && err.message) || err}`, false);
      }
      if (e) await PebsWeitergeben.fragenLaden(karte, e.quelle, true);
    }

    // Ab Assistent 1.68.0: Claude hat den Eintrag abgehakt (bzw. es ging nicht, bzw. es ist zurückgenommen)
    static erledigtHtml(k, x) {
      const r = x && x.erledigt;
      if (!r || !r.text) return "";
      const esc = PebsWeitergeben.esc;
      const zt = PebsWeitergeben.zeitText;
      if (r.zurueck) return `<div class="pebs-wg-erl pebs-wg-erl-zurueck"><ha-icon icon="mdi:undo-variant"></ha-icon><span>${esc(r.zurueck_text || "Abhaken zurückgenommen")} · ${esc(zt(r.zurueck))}</span></div>`;
      if (!r.ok) return `<div class="pebs-wg-erl pebs-wg-erl-fehler"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span>Nicht abgehakt: ${esc(r.text)}</span></div>`;
      return `<div class="pebs-wg-erl"><ha-icon icon="mdi:check-circle-outline"></ha-icon><span>${esc(String(r.text).replace(/\.\s*$/, ""))} – von Claude${r.zeit ? `, ${esc(zt(r.zeit))}` : ""}</span>`
        + `<button type="button" class="pebs-wg-knopf pebs-wg-leise" data-pebs-wg="erledigt-zurueck" data-pebs-wg-k="${k}" data-pebs-wg-q="${esc(x.id)}" title="Den Eintrag wieder öffnen"><ha-icon icon="mdi:undo-variant"></ha-icon><span>Rückgängig</span></button></div>`;
    }

    static async erledigtZurueck(karte, el) {
      const k = el.dataset.pebsWgK;
      const e = karte.__pebsWg && karte.__pebsWg.get(k);
      el.disabled = true;
      try {
        const r = await karte._hass.callWS({ type: "call_service", domain: "pebs_assistent", service: "auftrag", return_response: true, service_data: { aktion: "erledigt_zurueck", auftrag: el.dataset.pebsWgQ } });
        const a = (r && r.response) || {};
        if (!a.ok) throw new Error(a.fehler || "Zurücknehmen ging nicht.");
        PebsWeitergeben.hinweise.set(k, { text: a.text || "Zurückgenommen.", zeit: Date.now() });
      } catch (err) {
        PebsWeitergeben.meldung(karte, el, `Ging nicht: ${(err && err.message) || err}`, false);
      } finally {
        el.disabled = false;
      }
      if (e) await PebsWeitergeben.fragenLaden(karte, e.quelle, true);
    }

    // Kurze Rückmeldung am Knopf (ist er inzwischen neu gezeichnet, am neuen)
    static meldung(karte, el, text, ok = true) {
      const w = karte.shadowRoot;
      if (el && !el.isConnected && w && typeof w.querySelector === "function") {
        el = w.querySelector(`[data-pebs-wg="${el.dataset.pebsWg}"][data-pebs-wg-k="${el.dataset.pebsWgK}"]`) || el;
      }
      if (!el || !el.isConnected) return;
      if (el.__pebsWgVorher === undefined) el.__pebsWgVorher = el.innerHTML;
      el.innerHTML = `<ha-icon icon="${ok ? "mdi:check" : "mdi:alert-circle-outline"}"></ha-icon><span>${PebsWeitergeben.esc(text)}</span>`;
      el.classList.toggle("pebs-wg-ok", !!ok);
      el.classList.toggle("pebs-wg-fehler", !ok);
      clearTimeout(el.__pebsWgUhr);
      el.__pebsWgUhr = setTimeout(() => {
        el.innerHTML = el.__pebsWgVorher;
        el.__pebsWgVorher = undefined;
        el.classList.remove("pebs-wg-ok", "pebs-wg-fehler");
      }, 2500);
    }

    static navigieren(pfad) {
      if (!pfad) return;
      if (/^https?:/i.test(pfad)) {
        window.open(pfad, "_blank", "noopener");
        return;
      }
      window.history.pushState(null, "", pfad);
      window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
    }

    static esc(s) {
      return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }
  }
  PebsWeitergeben.FA_KARTE = "familienaufgaben-karte";
  PebsWeitergeben.SPEICHER = "pebs-weitergeben-aufgaben";
  PebsWeitergeben.OFFEN = ["geplant", "faellig", "laeuft"];
  PebsWeitergeben.liste = null;
  PebsWeitergeben.fragenCache = new Map(); // Herkunft → { zeit, liste, darf, sofort, naechster, laedt, karten, uhr }
  PebsWeitergeben.hinweise = new Map(); // Schlüssel → Hinweis nach dem Senden
  PebsWeitergeben.neuGezeigt = new Set(); // Antworten, die beim Zeigen neu waren (bleiben bis zum Neuladen markiert)
  PebsWeitergeben.CLAUDE_SENSOR = "sensor.pebs_assistent_in_arbeit"; // Zahlen der Fragen an Claude (Assistent ab 1.97.0)
  PebsWeitergeben.STIL = `.pebs-claude-zahl { display:inline-flex; align-items:center; justify-content:center; gap:2px; box-sizing:border-box;
      min-width:20px; height:20px; padding:0 6px 0 4px; margin-inline-start:6px; border-radius:10px; font-size:12px; font-weight:600; line-height:1;
      letter-spacing:0; vertical-align:middle; flex:none; white-space:nowrap; background:var(--accent-color, #ff9800); color:var(--text-accent-color, #fff); }
    .pebs-claude-zahl ha-icon { --mdc-icon-size:13px; width:13px; height:13px; display:inline-flex; flex:none; margin:0; color:inherit; }
    .pebs-wg { display:flex; flex-wrap:wrap; align-items:center; gap:6px; margin:8px 0 2px; }
    .pebs-wg .pebs-wg-knopf.pebs-wg-knopf { all:unset; box-sizing:border-box; display:inline-flex; align-items:center; gap:5px; min-height:30px;
      padding:4px 12px; margin:0; border-radius:16px; border:1px solid var(--divider-color, #ddd); font:inherit; font-size:.85rem; line-height:1.2;
      white-space:nowrap; color:var(--primary-color, #03a9f4); background:transparent; cursor:pointer; -webkit-user-select:none; user-select:none; }
    .pebs-wg .pebs-wg-knopf.pebs-wg-knopf ha-icon { --mdc-icon-size:18px; width:18px; height:18px; display:inline-flex; flex:none; margin:0; color:inherit; }
    .pebs-wg .pebs-wg-knopf.pebs-wg-knopf:hover { background:rgba(var(--rgb-primary-color, 3, 169, 244), .08); }
    .pebs-wg .pebs-wg-knopf.pebs-wg-knopf:focus-visible { outline:2px solid var(--primary-color, #03a9f4); outline-offset:1px; }
    .pebs-wg .pebs-wg-knopf.pebs-wg-knopf[disabled] { opacity:.55; cursor:progress; }
    .pebs-wg .pebs-wg-knopf.pebs-wg-knopf.pebs-wg-ok { color:var(--success-color, #43a047); border-color:currentColor; }
    .pebs-wg .pebs-wg-knopf.pebs-wg-knopf.pebs-wg-fehler { color:var(--error-color, #db4437); border-color:currentColor; white-space:normal; }
    .pebs-wg .pebs-wg-knopf.pebs-wg-knopf.pebs-wg-leise { color:var(--secondary-text-color, #727272); }
    .pebs-wg.pebs-wg-kompakt { margin:6px 0 0; gap:4px; }
    .pebs-wg.pebs-wg-kompakt .pebs-wg-knopf.pebs-wg-knopf { min-height:26px; padding:2px 9px; font-size:.78rem; }
    .pebs-wg.pebs-wg-kompakt .pebs-wg-knopf.pebs-wg-knopf ha-icon { --mdc-icon-size:16px; width:16px; height:16px; }
    .pebs-wg .pebs-wg-unten { flex-basis:100%; min-width:0; display:flex; flex-direction:column; gap:6px; }
    .pebs-wg .pebs-wg-unten:empty { display:none; }
    .pebs-wg .pebs-wg-angelegt { display:flex; align-items:center; gap:6px; font-size:.82rem; color:var(--secondary-text-color, #727272); }
    .pebs-wg .pebs-wg-angelegt ha-icon { --mdc-icon-size:16px; width:16px; height:16px; display:inline-flex; flex:none; margin:0; color:var(--success-color, #43a047); }
    .pebs-wg .pebs-wg-angelegt a { color:var(--primary-color, #03a9f4); cursor:pointer; text-decoration:none; }
    .pebs-wg .pebs-wg-klein { font-size:.78rem; line-height:1.35; color:var(--secondary-text-color, #727272); }
    .pebs-wg .pebs-wg-form { display:flex; flex-direction:column; gap:6px; padding:8px; border:1px solid var(--divider-color, #ddd); border-radius:10px; }
    .pebs-wg .pebs-wg-form textarea { box-sizing:border-box; width:100%; min-height:54px; resize:vertical; margin:0; font:inherit; font-size:.9rem;
      padding:6px 8px; border-radius:8px; border:1px solid var(--divider-color, #ddd); background:var(--card-background-color, #fff); color:var(--primary-text-color, #212121); }
    .pebs-wg .pebs-wg-form select { box-sizing:border-box; max-width:100%; margin:0; font:inherit; font-size:.85rem; padding:4px 6px; border-radius:8px;
      border:1px solid var(--divider-color, #ddd); background:var(--card-background-color, #fff); color:var(--primary-text-color, #212121); }
    .pebs-wg .pebs-wg-zeile { display:flex; flex-wrap:wrap; align-items:center; gap:6px; }
    .pebs-wg .pebs-wg-auftrag { border:1px solid var(--divider-color, #ddd); border-radius:10px; padding:6px 10px; font-size:.88rem; line-height:1.4; }
    .pebs-wg .pebs-wg-auftrag.pebs-wg-neu { border-color:var(--success-color, #43a047); }
    .pebs-wg .pebs-wg-q, .pebs-wg .pebs-wg-a { display:flex; align-items:flex-start; gap:8px; }
    .pebs-wg .pebs-wg-q > div, .pebs-wg .pebs-wg-a > div { min-width:0; flex:1; }
    .pebs-wg .pebs-wg-a { margin-top:6px; padding-top:6px; border-top:1px dashed var(--divider-color, #ddd); }
    .pebs-wg .pebs-wg-q > ha-icon, .pebs-wg .pebs-wg-a > ha-icon { --mdc-icon-size:18px; width:18px; height:18px; display:inline-flex; flex:none; margin:1px 0 0; color:var(--secondary-text-color, #727272); }
    .pebs-wg .pebs-wg-a > ha-icon { color:var(--primary-color, #03a9f4); }
    .pebs-wg .pebs-wg-text { white-space:pre-line; overflow-wrap:anywhere; }
    .pebs-wg .pebs-wg-auftrag .pebs-wg-zeile { margin-top:4px; }
    .pebs-wg .pebs-wg-auftrag .pebs-wg-form.pebs-wg-antwort { margin-top:6px; }
    .pebs-wg .pebs-wg-erl { display:flex; flex-wrap:wrap; align-items:center; gap:6px; margin-top:6px; padding:4px 8px; border-radius:8px;
      font-size:.85rem; line-height:1.35; background:rgba(67, 160, 71, .1); }
    .pebs-wg .pebs-wg-erl > span { flex:1; min-width:160px; overflow-wrap:anywhere; }
    .pebs-wg .pebs-wg-erl > ha-icon { --mdc-icon-size:18px; width:18px; height:18px; display:inline-flex; flex:none; margin:0; color:var(--success-color, #43a047); }
    .pebs-wg .pebs-wg-erl.pebs-wg-erl-fehler { background:rgba(219, 68, 55, .08); }
    .pebs-wg .pebs-wg-erl.pebs-wg-erl-fehler > ha-icon { color:var(--error-color, #db4437); }
    .pebs-wg .pebs-wg-erl.pebs-wg-erl-zurueck { background:transparent; padding-left:0; color:var(--secondary-text-color, #727272); }
    .pebs-wg .pebs-wg-erl.pebs-wg-erl-zurueck > ha-icon { color:inherit; }
    @media print { .pebs-wg { display:none !important; } }`;
  // ------------------------------------------------------------------ Ende „Weitergeben“

  // ------------------------------------------------------------------ Felder im Karten-Editor (gleich in allen peBs-Karten)
  // Macht alle Einstellungen einer Karte im Editor von Home Assistant als Felder änderbar, ohne Code. Karten geben
  // PebsFelder.form([...]) in getConfigForm() zurück, Zeilen einer Entitäten-Karte PebsFelder.element([...]) in getConfigElement()
  // (dort kennt Home Assistant getConfigForm nicht). Lange Listen immer ans Ende, Überschriften und Farben nach oben.
  // Keine Listen in Listen: Home Assistant öffnet je Eintrag ein Fenster, ein zweites darin geht nicht zuverlässig.
  class PebsFelder {
    static feld(name, label, selector, hilfe = "", mehr = {}) { return { name, label, selector, hilfe, ...mehr }; }
    static text(name, label, hilfe, mehr) { return PebsFelder.feld(name, label, { text: {} }, hilfe, mehr); }
    static langtext(name, label, hilfe) { return PebsFelder.feld(name, label, { text: { multiline: true } }, hilfe); }
    static texte(name, label, hilfe) { return PebsFelder.feld(name, label, { text: { multiple: true } }, hilfe); }
    static zahl(name, label, min, max, einheit, hilfe, step = 1) {
      return PebsFelder.feld(name, label, { number: { min, max, step, mode: "box", ...(einheit ? { unit_of_measurement: einheit } : {}) } }, hilfe);
    }
    static schalter(name, label, hilfe) { return PebsFelder.feld(name, label, { boolean: {} }, hilfe); }
    static symbol(name, label) { return PebsFelder.feld(name, label, { icon: {} }); }
    static entitaet(name, label, domain, hilfe, mehr) {
      return PebsFelder.feld(name, label, { entity: domain ? { filter: { domain } } : {} }, hilfe, mehr);
    }
    static wahl(name, label, werte, hilfe, mehr = {}) {
      return PebsFelder.feld(name, label, { select: { mode: "dropdown", options: werte.map(([value, text]) => ({ value: String(value), label: text })), ...mehr } }, hilfe);
    }
    static liste(name, label, titel, zweite, felder, hilfe) {
      const fields = Object.fromEntries(felder.map((f) => [f.name, { label: f.label, selector: f.selector, ...(f.required ? { required: true } : {}) }]));
      return PebsFelder.feld(name, label, { object: { multiple: true, label_field: titel, ...(zweite ? { description_field: zweite } : {}), fields } }, hilfe);
    }
    // Aufklappbare Gruppe; mit name liegen die Werte darin unter diesem Namen, sonst direkt in der Karte
    static gruppe(name, title, icon, schema, offen = false) {
      return { name: name || title, type: "expandable", title, icon, expanded: offen, schema, ...(name ? {} : { flatten: true }) };
    }
    static form(schema) {
      return { schema, computeLabel: (s) => s.label || s.title || s.name, computeHelper: (s) => s.hilfe || "" };
    }
    // Geleerte Felder kommen als undefined – sie sollen den Standard der Karte nicht überschreiben
    static sauber(c) { return Object.fromEntries(Object.entries(c || {}).filter(([, w]) => w !== undefined && w !== null)); }
    static element(schema) {
      if (!customElements.get("pebs-felder-editor")) customElements.define("pebs-felder-editor", class extends HTMLElement {
        set hass(h) { this._h = h; if (this._f) this._f.hass = h; }
        setConfig(c) {
          this._c = c;
          if (!this._f) {
            const f = (this._f = document.createElement("ha-form"));
            Object.assign(f, this.felder);
            f.addEventListener("value-changed", (ev) => {
              ev.stopPropagation();
              this._c = { ...this._c, ...ev.detail.value };
              for (const k of Object.keys(this._c)) if (this._c[k] === undefined) delete this._c[k];
              f.data = this._c;
              this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: this._c }, bubbles: true, composed: true }));
            });
            this.appendChild(f);
          }
          this._f.hass = this._h;
          this._f.data = c;
        }
      });
      const e = document.createElement("pebs-felder-editor");
      e.felder = PebsFelder.form(schema);
      return e;
    }
  }
  // ------------------------------------------------------------------ Ende „Felder im Karten-Editor“

  class FahrtenbuchKarte extends HTMLElement {
    static getConfigForm() {
      const F = PebsFelder;
      return F.form([
        F.text("titel", "Überschrift"),
        F.texte("personen", "Fahrer zum Antippen", "Je Fahrer eine Zeile, in der Reihenfolge der Knöpfe."),
        F.wahl("tab", "Reiter beim ersten Öffnen", TABS, "Danach merkt sich jedes Gerät den zuletzt benutzten Reiter."),
        F.entitaet("sensor", "Sensor des Fahrtenbuchs (meist leer lassen)", "sensor", "Leer = sensor.fahrtenbuch."),
      ]);
    }

    // Rückmeldung beim Speichern im Dialog (Knopf blinkt, dann ✓ oder ✗); der Dialog wird jedes Mal neu angelegt
    get _spDlg() {
      const wurzel = this._dlgHost && this._dlgHost.shadowRoot;
      if (!wurzel) return null;
      if (!this.__spDlg || this.__spDlg.wurzel !== wurzel) this.__spDlg = new PebsSpeichern(wurzel);
      return this.__spDlg;
    }

    // dasselbe für „Speichern“ in den Einstellungen (blauer Bereich über der Karte, ab 1.21.0)
    get _spKarte() {
      if (!this.__spKarte) this.__spKarte = new PebsSpeichern(this.shadowRoot);
      return this.__spKarte;
    }

    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      PebsPosition.anbinden(this.shadowRoot);
      this._mk = new PebsMarkieren(this.shadowRoot, { tips: ".sc-tip" });
      PebsLeeren.anbinden(this.shadowRoot); // ✕ zum Leeren in allen Eingabe- und Suchfeldern
      this._daten = null;
      this._monat = "";
      this._ladeNr = 0;
      this._laedt = false;
      this._fehler = "";
      this._meldung = "";
      this._dlg = null;
      this._dlgHost = null;
      this._hilfeOffen = new Set(); // offene Erklärungen (data-hilfe)
      // Der Klick merkt den neuen Zustand sofort (falls gleich neu gezeichnet wird), „toggle“ gleicht danach ab.
      this.shadowRoot.addEventListener("click", (e) => {
        const d = e.target && e.target.closest ? e.target.closest("summary")?.parentElement : null;
        if (d && d.dataset && d.dataset.hilfe) { if (d.open) this._hilfeOffen.delete(d.dataset.hilfe); else this._hilfeOffen.add(d.dataset.hilfe); }
      }, true);
      this.shadowRoot.addEventListener("toggle", (e) => {
        const d = e.target;
        if (d && d.dataset && d.dataset.hilfe) { if (d.open) this._hilfeOffen.add(d.dataset.hilfe); else this._hilfeOffen.delete(d.dataset.hilfe); }
      }, true);
      this.shadowRoot.addEventListener("click", (e) => this._klick(e));
      // Einstellungen im blauen Bereich (ab 1.21.0)
      this.shadowRoot.addEventListener("click", (e) => this._esKlick(e));
      this.shadowRoot.addEventListener("change", (e) => this._esFeld(e, true));
      this.shadowRoot.addEventListener("input", (e) => this._esFeld(e, false));
      this.shadowRoot.addEventListener("keydown", (e) => {
        const t = e.target;
        if ((e.key === "Enter" || e.key === " ") && t && t.dataset && t.dataset.a && t.getAttribute("role") === "button") {
          e.preventDefault();
          this._klick(e);
        }
      });
      // Summen-Diagramm: Werte zur Säule beim Zeigen mit der Maus und beim Tastatur-Fokus (Antippen: siehe _klick)
      this.shadowRoot.addEventListener("pointerover", (e) => {
        if (e.pointerType !== "mouse") return;
        const sp = e.composedPath().find((x) => x && x.classList && x.classList.contains("sp"));
        if (sp) this._tipZeigen(sp, false);
      });
      this.shadowRoot.addEventListener("pointerout", (e) => {
        if (e.pointerType !== "mouse" || this._tipFest) return;
        const zu = e.relatedTarget;
        if (!(zu && zu.closest && zu.closest(".sp"))) this._tipWeg();
      });
      this.shadowRoot.addEventListener("focusin", (e) => {
        const t = e.target;
        if (t && t.classList && t.classList.contains("sp")) this._tipZeigen(t, false);
      });
      this.shadowRoot.addEventListener("focusout", (e) => {
        const t = e.target;
        if (t && t.classList && t.classList.contains("sp") && !this._tipFest) this._tipWeg();
      });
    }

    static getStubConfig() {
      return {};
    }

    setConfig(config) {
      const cfg = { ...STANDARD, ...PebsFelder.sauber(config) };
      if (!Array.isArray(cfg.personen)) cfg.personen = STANDARD.personen;
      this._cfg = cfg;
      if (!this._tab) {
        let t = "";
        try { t = localStorage.getItem("fbk_tab") || ""; } catch (e) { /* egal */ }
        const gueltig = (x) => TABS.some(([k]) => k === x);
        this._tab = gueltig(t) ? t : gueltig(cfg.tab) ? cfg.tab : "fahrten";
      }
      if (!this._aw) {
        let aw = null;
        try { aw = JSON.parse(localStorage.getItem("fbk_aw") || "null"); } catch (e) { /* egal */ }
        this._aw = awPruefen(aw);
      }
      if (this._hass) this._render();
    }

    set hass(hass) {
      this._hass = hass;
      if (!this._cfg) return;
      const st = hass.states[this._cfg.sensor];
      const attr = (st && st.attributes) || {};
      const ver = attr.version === undefined ? undefined : `${attr.version}|${attr.tankbelege_neu ?? ""}`;
      const offen = attr.offen || "";
      const an = this._cfg.astra_annahme ? hass.states[this._cfg.astra_annahme] : null;
      const annahme = istZahl(attr.annahme_l100) ? Number(attr.annahme_l100) : an ? parseFloat(an.state) : NaN;
      if (attr.namen) namenSetzen(attr.namen);
      if (!this._gestartet) {
        this._gestartet = true;
        this._ver = ver;
        this._offen = offen;
        this._annahme = annahme;
        this._render();
        this._laden();
        return;
      }
      let neu = false;
      if (ver !== undefined && ver !== this._ver) {
        this._ver = ver;
        clearTimeout(this._verTimer);
        this._verTimer = setTimeout(() => this._laden(), 1000);
      }
      if (offen !== this._offen) {
        this._offen = offen;
        neu = true;
      }
      if (!Object.is(annahme, this._annahme)) {
        this._annahme = annahme;
        neu = true;
      }
      if (PebsWeitergeben.claudeNeu(this, hass)) neu = true;
      if (neu) this._render();
    }

    // ab 1.18.0: Reiter für die Fragen an Claude (Baustein „Weitergeben“ schickt ihn mit)
    pebsReiter() {
      return this._tab || "";
    }

    getCardSize() {
      return 10;
    }

    getGridOptions() {
      return { columns: 12, min_columns: 6 };
    }

    connectedCallback() {
      this._sichtbar = () => {
        if (document.visibilityState === "visible" && this._hass && this._daten) this._laden();
      };
      document.addEventListener("visibilitychange", this._sichtbar);
      if (this._hass && this._daten) {
        this._laden();
        this._offenLaden(true); // z. B. zurück aus dem peBs Assistent: dort Entschiedenes gleich zeigen
      }
    }

    disconnectedCallback() {
      clearTimeout(this._verTimer);
      clearTimeout(this._meldungTimer);
      if (this._sichtbar) document.removeEventListener("visibilitychange", this._sichtbar);
      // Eine offene Maske bleibt: Die Home-Assistant-App springt z. B. nach der Fotoauswahl auf die erste Ansicht
      // („erste Ansicht beim App-Start“). Nach dem Speichern geht es zurück zur Karte.
    }

    // ---- Daten ----

    async _dienst(name, daten) {
      const integration = !!(this._hass.services && this._hass.services.fahrtenbuch);
      const domain = integration ? "fahrtenbuch" : "pyscript";
      const service = integration ? name.replace(/^fahrtenbuch_/, "") : name;
      const res = await this._hass.callWS({ type: "call_service", domain, service, service_data: daten || {}, return_response: true });
      return (res && res.response) || {};
    }

    async _laden() {
      if (!this._hass) return;
      const nr = ++this._ladeNr;
      this._laedt = true;
      this._render();
      try {
        const alle = this._tab === "summen";
        let antwort;
        try {
          antwort = await this._dienst("fahrtenbuch_liste", alle ? { monat: this._monat || "", alle_ladungen: true } : { monat: this._monat || "" });
        } catch (err) {
          if (!alle) throw err;
          // ältere Fahrtenbuch-Version ohne alle_ladungen: ohne Summen weiter
          antwort = await this._dienst("fahrtenbuch_liste", { monat: this._monat || "" });
        }
        if (nr !== this._ladeNr) return;
        if (!antwort || antwort.ok === false || !antwort.summe_monat) throw new Error((antwort && antwort.fehler) || "keine Daten");
        if (antwort.namen) namenSetzen(antwort.namen);
        if (istZahl(antwort.annahme_l100) && !this._cfg.astra_annahme) this._annahme = Number(antwort.annahme_l100);
        this._daten = antwort;
        this._monat = antwort.monat;
        this._fehler = "";
        this._offenLaden();
      } catch (err) {
        if (nr !== this._ladeNr) return;
        this._fehler = "Fahrtenbuch nicht erreichbar: " + fehlerText(err);
      }
      this._laedt = false;
      this._render();
    }

    _modell() {
      const st = this._hass && this._hass.states[this._cfg.sensor];
      return {
        cfg: this._cfg,
        daten: this._daten,
        tab: this._tab,
        aw: this._aw || AW_STANDARD,
        monat: this._monat || (this._daten && this._daten.monat) || heuteIn(this._tz()).slice(0, 7),
        heute: heuteIn(this._tz()),
        laedt: this._laedt,
        fehler: this._fehler,
        meldung: this._meldung,
        offen: this._offen || (st ? "" : (this._daten && this._daten.offen) || ""),
        annahme: Number.isFinite(this._annahme) ? this._annahme : null,
        konto: this._kontoModell(),
        luecken: ((((this._offenDaten || {}).gruppen || []).find((g) => g.key === "luecken") || {}).eintraege) || [],
        assistent: this._assistentDa(),
        hilfeOffen: this._hilfeOffen,
        // ab 1.18.0: orange Zahl der Fragen an Claude je Reiter (ältere ohne Reiter bei „Fahrten“)
        claude: ((cz) => (k) => PebsWeitergeben.claudeZahl(this, cz[k]))(PebsWeitergeben.claudeJeReiter(this, FBK_HERKUNFT, TABS.map((t) => t[0]), "fahrten")),
        wg: (id, titel, bereich, kompakt) => PebsWeitergeben.knoepfe(this, { id, titel, dom: bereich, quelle: FBK_HERKUNFT, tags: ["Auto"] }, { kompakt }),
      };
    }

    // peBs Assistent installiert und seine Karte geladen (window.pebsAssistent)? Dann wird dort hochgeladen und
    // entschieden; ist er nicht erreichbar (z. B. keine Karte auf einem Dashboard), bleibt alles hier.
    _assistentDa() {
      const h = this._hass;
      return !this._assistentAus && !!(window.pebsAssistent && h && h.services && h.services.pebs_assistent);
    }

    _kontoModell() {
      const o = this._offenDaten;
      if (!o || !o.konto) return null;
      const gruppe = (o.gruppen || []).find((g) => g.key === "tankzahlungen");
      // nur Zahlungen – Vorschläge für Regeln gibt es im peBs Assistent
      const eintraege = gruppe ? (gruppe.eintraege || []).filter((e) => !e.art) : null;
      return { anzahl: (o.anzahl && o.anzahl.tankzahlungen) || 0, eintraege };
    }

    // Ab 1.19.0, nur ohne peBs Assistent: fehlenden Tankbeleg hier entscheiden
    async _lueckeEntscheiden(id, aktion) {
      if (aktion === "nachtragen") return this._dialogTanken(null);
      try {
        const r = await this._dienst("assistent_entscheiden", { gruppe: "luecken", id, aktion });
        await this._pruefe(r);
        this._nachAenderung(r.text || "Erledigt");
        this._offenLaden(true);
      } catch (err) {
        this._melden("Nicht gespeichert: " + fehlerText(err));
      }
    }

    // Offene Tankbelege und Tankzahlungen (fahrtenbuch.assistent_offen) – mit Assistent nur die Zahlen, ohne ihn die
    // Liste der Zahlungen zum Eintragen hier; höchstens alle 30 Sekunden, nach eigenen Änderungen sofort
    async _offenLaden(frisch = false) {
      const h = this._hass;
      if (!h || !h.services || !h.services.fahrtenbuch || !h.services.fahrtenbuch.assistent_offen) return;
      if (this._offenLaeuft || (!frisch && this._offenDaten && Date.now() - this._offenDaten.zeit < 30000)) return;
      this._offenLaeuft = true;
      try {
        const res = await this._dienst("assistent_offen", this._assistentDa() ? { nur_anzahl: true } : {});
        this._offenDaten = res && res.ok ? { ...res, zeit: Date.now() } : null;
      } catch (err) {
        this._offenDaten = null;
      } finally {
        this._offenLaeuft = false;
      }
      this._render();
    }

    // In den peBs Assistent springen (Upload oder Entscheidungen), mit Link zurück hierher
    async _zumAssistenten(auftrag) {
      let ok = false;
      try {
        ok = await window.pebsAssistent.oeffnen(this._hass, {
          zurueck: location.pathname + location.search,
          zurueckText: "Zurück zur Tankbelege-Übersicht",
          herkunft: "Fahrtenbuch › Tanken",
          ...auftrag,
        });
      } catch (err) {
        ok = false;
      }
      if (ok) return true;
      this._assistentAus = true;
      this._melden("peBs Assistent nicht erreichbar – eingetragen wird hier.");
      this._offenLaden(true);
      return false;
    }

    // Tankzahlung laut Konto eintragen: Datum, Betrag und Tankstelle vorbelegt, Liter und km-Stand fehlen noch
    _dialogKonto(b) {
      this._dialogTanken(null);
      const f = this._dlg.f;
      f.datum = String(b.datum || "").slice(0, 10) || f.datum;
      f.datumGetippt = true;
      if (istZahl(b.betrag)) {
        f.betrag = feldWert(b.betrag);
        f.betragGetippt = true;
      }
      if (b.titel) f.notiz = b.titel;
      this._dialogRender(true);
    }

    async _kontoVerwerfen(id) {
      try {
        const r = await this._dienst("assistent_entscheiden", { gruppe: "tankzahlungen", id, aktion: "verwerfen" });
        this._melden(r && r.ok ? r.text || "Verworfen" : "Nicht verworfen: " + ((r && r.fehler) || "unbekannter Fehler"));
      } catch (err) {
        this._melden("Nicht verworfen: " + fehlerText(err));
      }
      this._offenLaden(true);
    }

    _tz() {
      return (this._hass && this._hass.config && this._hass.config.time_zone) || undefined;
    }

    pebsEinstellungenPlatz() { return PebsLeiste.platz(this); }
    get pebsVersion() { return FBK_VERSION; } // steht rechts in der Kopfzeile des grünen und des blauen Bereichs

    _render() {
      if (this._mk.halten(() => this._render())) return;
      if (!this._cfg || !this._hass) return;
      this.classList.toggle("dunkel", !!(this._hass.themes && this._hass.themes.darkMode));
      this._tipEl = null;
      this._tipFest = false;
      const m = { ...this._modell(), hilfeOben: true }; // ab 1.20.0: Erklärungen stehen hinter dem Fragezeichen über der Karte
      this.shadowRoot.innerHTML = `<style>${KARTEN_CSS}${EINST_CSS}</style>${karteHtml(m)}`;
      PebsKlappen.anbinden(this.shadowRoot);
      this._plZeichnen(m);
    }

    /* Zeile mit Fragezeichen und Zahnrad über der Karte (Baustein PebsLeiste). Ab 1.21.0 stehen dort auch die Einstellungen
       (früher ein Fenster): Der Entwurf this._es entsteht beim Öffnen und bleibt, solange etwas geändert ist. */
    _plZeichnen(m) {
      if (!this.shadowRoot.firstChild) return;
      if (!m) m = { ...this._modell(), hilfeOben: true };
      if (!PebsLeiste.offen(this, "einst") && !this._esGeaendert) this._es = null;
      PebsLeiste.zeichnen(this, m.daten ? {
        hilfe: () => [["Zu diesem Reiter", hilfeTabHtml(m)], ["Allgemein", hilfeAllgemeinHtml(m)]],
        einst: () => {
          if (!this._es) this._esAnlegen();
          return einstellungenHtml(this._es, m);
        },
        einstHilfe: () => hilfeEinstHtml(m),
        geaendert: !!this._esGeaendert,
        schonen: true, // nicht neu setzen, während in einem Feld getippt wird
        neu: () => this._render(),
      } : {});
    }

    // Entwurf der Einstellungen – wird erst mit „Speichern“ übernommen
    _esAnlegen() {
      const daten = this._daten;
      const e = daten.einstellungen || {};
      const ortpreise = {};
      for (const p of daten.ortpreise || []) ortpreise[p.key] = feldWert(p.preis_kwh);
      this._es = {
        art: "einstellungen", busy: false, fehler: "", info: "", ortLoeschen: "", nachtragen: false,
        f: { sonne: feldWert(e.sonne_ct), osm: !!e.adressen_osm, ortpreise },
      };
      this._esGeaendert = false;
    }

    // Knoten mit den Einstellungen – nur solange der blaue Bereich offen ist
    _esKnoten() {
      const p = this._pl;
      return p && p.einst && p.knoten ? p.knoten.querySelector("#pl-einst-inhalt") : null;
    }

    // Einstellungen neu zeichnen (nach einem Klick oder Haken)
    _esZeichnen() {
      const z = this._esKnoten(), a = this.shadowRoot.activeElement;
      // Der Baustein lässt den Bereich stehen, solange ein Feld darin ausgewählt ist – auch ein Haken. Deshalb vorher abwählen.
      if (z && a && z.contains(a) && typeof a.blur === "function") a.blur();
      this._plZeichnen();
    }

    // merkt, dass etwas geändert und noch nicht gespeichert ist (oranger Punkt am Zahnrad)
    _esMerk() {
      if (this._esGeaendert || !this._es) return;
      this._esGeaendert = true;
      const p = this._pl;
      if (p && p.knoten && p.opt) {
        p.opt.geaendert = true;
        PebsLeiste.leiste(this);
      }
    }

    _esBusy(an) {
      if (!this._es) return;
      this._es.busy = an;
      if (an) this._es.fehler = "";
      this._esZeichnen();
    }

    // Fehler in den Einstellungen zeigen; gibt false zurück (= nicht gespeichert, für die Rückmeldung am Knopf)
    _esFehler(text) {
      if (!this._es) return false;
      this._es.busy = false;
      this._es.fehler = text;
      this._esZeichnen();
      const z = this._esKnoten(), el = z && z.querySelector(".fehler");
      if (el) PebsPosition.zeigen(el);
      return false;
    }

    _esFeld(e, geaendert) {
      const z = this._esKnoten(), d = this._es;
      if (!z || !d) return;
      const el = e.composedPath().find((x) => x && x.dataset && (x.dataset.f || x.dataset.op));
      if (!el || !z.contains(el)) return;
      if (el.dataset.op) d.f.ortpreise[el.dataset.op] = el.value;
      else d.f[el.dataset.f] = el.type === "checkbox" ? el.checked : el.value;
      this._esMerk();
      if (geaendert && el.type === "checkbox") this._esZeichnen();
    }

    _esKlick(e) {
      const z = this._esKnoten(), d = this._es;
      if (!z || !d) return;
      const el = e.composedPath().find((x) => x && x.dataset && x.dataset.e);
      if (!el || !z.contains(el) || d.busy || el.disabled) return;
      const a = el.dataset.e;
      const v = el.dataset.v;
      if (a === "speichern") this._spKarte.speichern(el, () => this._einstellungenSpeichern());
      else if (a === "verwerfen") {
        this._es = null;
        this._esGeaendert = false;
        this._esZeichnen();
      } else if (a === "ort-loeschen") {
        d.ortLoeschen = v;
        this._esZeichnen();
      } else if (a === "ort-loeschen-ja") this._ortLoeschen(v);
      else if (a === "nachtragen") this._nachtragen();
    }

    _melden(text) {
      this._meldung = text;
      clearTimeout(this._meldungTimer);
      this._meldungTimer = setTimeout(() => {
        this._meldung = "";
        this._render();
      }, 6000);
      this._render();
    }

    // ---- Klicks in der Karte ----

    _klick(e) {
      const el = e.composedPath().find((x) => x && x.dataset && x.dataset.a);
      if (!el || el.disabled || el.dataset.a !== "sp") this._tipWeg();
      if (!el || el.disabled) return;
      const a = el.dataset.a;
      const v = el.dataset.v;
      const id = el.dataset.id;
      const d = this._daten;
      if (a === "tab") {
        this._tab = v;
        try { localStorage.setItem("fbk_tab", v); } catch (err) { /* egal */ }
        this._render();
        if (v === "summen" && d && !Array.isArray(d.ladungen_alle) && !this._laedt) this._laden();
      } else if (a === "aw") {
        this._aw = awPruefen({ ...this._aw, [el.dataset.k]: v });
        try { localStorage.setItem("fbk_aw", JSON.stringify(this._aw)); } catch (err) { /* egal */ }
        this._render();
      } else if (a === "sp") {
        // Antippen: Werte der Säule als Zettel, der stehen bleibt und sich markieren und kopieren lässt
        this._tipZeigen(el, false);
        const tip = el.closest(".sc") && el.closest(".sc").querySelector(".sc-tip");
        const html = tip && !tip.hidden ? tip.innerHTML : "";
        this._tipWeg();
        if (html) this._mk.zeigen(html, e, el);
      } else if (a === "monat") {
        const monate = [...((d && d.monate) || [])].sort();
        const neu = monate[monate.indexOf(this._monat) + parseInt(v, 10)];
        if (neu) {
          this._monat = neu;
          this._laden();
        }
      } else if (a === "einstellungen") {
        if (d) this._einstellungenOeffnen();
      } else if (a === "fahrt") {
        const f = ((d && d.fahrten) || []).find((x) => x.id === id);
        if (f) this._dialogFahrt(f);
      } else if (a === "ladung") {
        const l = ((d && d.ladungen) || []).find((x) => x.id === id);
        if (l) this._dialogLadung(l);
      } else if (a === "tankung") {
        const t = ((d && d.tankungen) || []).find((x) => x.id === id);
        if (t) this._dialogTanken(t);
      } else if (a === "tanken-neu") {
        if (this._assistentDa()) this._zumAssistenten({ ansicht: "hochladen", ziel: "fahrtenbuch", titel: "Tankbeleg hochladen" }).then((ok) => ok || this._dialogTanken(null));
        else this._dialogTanken(null);
      } else if (a === "tanken-ohne") {
        this._dialogTanken(null);
      } else if (a === "assistent-zahlungen" || a === "assistent-belege" || a === "assistent-luecken") {
        this._zumAssistenten({ ansicht: "entscheiden", ziel: "fahrtenbuch", gruppe: a === "assistent-belege" ? "tankbelege" : a === "assistent-luecken" ? "luecken" : "tankzahlungen" });
      } else if (a === "luecke") {
        this._lueckeEntscheiden(id, el.dataset.v);
      } else if (a === "konto-weg") {
        this._kontoVerwerfen(id);
      } else if (a === "vorschlag") {
        const v = vorschlaegeVon(d).find((x) => x.id === id);
        if (v) this._dialogVorschlag(v);
      } else if (a === "vorschlag-weg") {
        this._vorschlagVerwerfen(id);
      } else if (a === "konto-tanken") {
        const k = this._kontoModell();
        const b = ((k && k.eintraege) || []).find((x) => x.id === id);
        if (b) this._dialogKonto(b);
      }
    }

    // ---- Summen: Wert zur Säule beim Zeigen, Antippen oder per Tastatur ----

    _summenJetzt() {
      const d = this._daten;
      if (!d || !Array.isArray(d.ladungen_alle)) return null;
      const m = this._modell();
      const aw = awPruefen(m.aw);
      return { r: summen(d.ladungen_alle, aw.sicht, aw.zeitraum, m.monat, m.heute), mass: aw.mass };
    }

    _tipZeigen(el, fest) {
      const sc = el.closest(".sc");
      const tip = sc && sc.querySelector(".sc-tip");
      const plot = sc && sc.querySelector(".sc-p");
      const s = this._summenJetzt();
      const z = s && s.r.achse[Number(el.dataset.i)];
      if (!tip || !plot || !z || !(z.ladungen > 0)) {
        this._tipWeg();
        return;
      }
      if (this._tipEl && this._tipEl !== el) this._tipEl.classList.remove("hv");
      const neu = (tag, cls, text) => {
        const x = document.createElement(tag);
        if (cls) x.className = cls;
        if (text !== undefined) x.textContent = text;
        return x;
      };
      const wt = (v) => (s.mass === "eur" ? eur(v) : `${zahl(v, 1)}${NB}kWh`);
      tip.textContent = "";
      tip.append(neu("div", "tk", z.titel));
      for (const t of [...s.r.teile].reverse()) {
        const zeile = neu("div", "tz");
        zeile.append(neu("i", t.cls), neu("b", "", wt(s.mass === "eur" ? z.eur[t.k] : z.kwh[t.k])), neu("span", "", t.name));
        tip.append(zeile);
      }
      tip.append(neu("div", "ts", `zusammen ${wt(s.mass === "eur" ? z.summe_eur : z.summe_kwh)}${z.offen_n ? ` · ${z.offen_n}${NB}ohne Preis` : ""}`));
      tip.hidden = false;
      const p = plot.getBoundingClientRect();
      const c = el.getBoundingClientRect();
      const bar = (el.querySelector(".sb") || el).getBoundingClientRect();
      const tw = tip.offsetWidth;
      const th = tip.offsetHeight;
      const mitte = c.left - p.left + c.width / 2;
      let links = mitte - tw / 2;
      let oben = bar.top - p.top - th - 6;
      if (oben < 0) {
        // kein Platz über der Säule: daneben, oben im Diagramm
        oben = 0;
        links = mitte < p.width / 2 ? c.right - p.left + 4 : c.left - p.left - tw - 4;
      }
      tip.style.left = `${Math.max(0, Math.min(p.width - tw, links))}px`;
      tip.style.top = `${oben}px`;
      el.classList.add("hv");
      this._tipEl = el;
      this._tipFest = !!fest;
    }

    _tipWeg() {
      const el = this._tipEl;
      if (el) {
        el.classList.remove("hv");
        const sc = el.closest(".sc");
        const tip = sc && sc.querySelector(".sc-tip");
        if (tip) tip.hidden = true;
      }
      this._tipEl = null;
      this._tipFest = false;
    }

    // ---- Dialoge öffnen ----

    _dialogFahrt(f) {
      this._dlg = {
        art: "fahrt", e: f, schritt: "form", busy: false, fehler: "",
        f: { von: f.von_eigen || "", nach: f.nach_eigen || "", vonMerken: false, nachMerken: false, fahrer: f.fahrer || "", notiz: f.notiz || "" },
      };
      this._dialogZeigen();
    }

    _dialogLadung(l) {
      this._dlg = {
        art: "ladung", e: l, schritt: "form", busy: false, fehler: "",
        f: {
          ort: l.ort_eigen || "", ortMerken: false, kwh: feldWert(l.kwh_eingetragen), preis: feldWert(l.preis_eingetragen),
          betrag: feldWert(l.betrag_eingetragen), preisMerken: false, notiz: l.notiz || "",
        },
      };
      this._dialogZeigen();
    }

    _dialogTanken(t) {
      const daten = this._daten || {};
      const bp = daten.einstellungen && daten.einstellungen.benzinpreis;
      this._dlg = {
        art: "tanken", e: t, schritt: "form", busy: false, fehler: "", frage: "",
        f: t
          ? { id: t.id, datum: t.datum, km: String(t.km_stand ?? ""), liter: feldWert(t.liter), preis: feldWert(t.preis_l), betrag: feldWert(t.eur), voll: !!t.voll, notiz: t.notiz || "", preisGetippt: false, betragGetippt: false, beleg: t.beleg || "", belegAlt: t.beleg || "" }
          : { id: "", datum: heuteIn(this._tz()), km: "", liter: "", preis: feldWert(bp), betrag: "", voll: true, notiz: "", preisGetippt: false, betragGetippt: false, beleg: "", belegAlt: "" },
        beleg: t && t.beleg ? { id: t.beleg, status: "laden", typ: "", werte: {} } : null,
        belegLaedt: false, belegFehler: "", belegGross: false, belegEingetragen: false, belegHochladen: null,
        hochgeladen: [], abgenommen: [], vorschlag: "",
      };
      this._dialogZeigen();
      if (this._dlg.beleg) this._belegLaden(this._dlg);
    }

    // Vorschlag eintragen: neue Tankung mit den Werten und dem Beleg, nur der km-Stand fehlt noch
    _dialogVorschlag(v) {
      this._dialogTanken(null);
      const d = this._dlg;
      const f = d.f;
      if (/^\d{4}-\d{2}-\d{2}$/.test(String(v.datum || ""))) f.datum = v.datum;
      f.datumGetippt = true;
      belegWerteEintragen(f, v.werte, false, true);
      f.beleg = v.id;
      d.vorschlag = v.id;
      d.beleg = { ...v, vorschau: "" };
      d.belegEingetragen = true;
      this._dialogRender(true);
      this._belegBild(d, d.beleg);
    }

    async _vorschlagVerwerfen(id) {
      try {
        await this._pruefe(await this._dienst("fahrtenbuch_tankbelege_verwerfen", { id }));
        this._melden("Beleg verworfen – in Paperless bleibt er");
      } catch (err) {
        this._melden("Nicht verworfen: " + fehlerText(err));
      }
      this._laden();
    }

    // Hochgeladene Belege, die keine Tankung bekommen, nicht als Vorschlag anbieten
    _belegeVerwerfen(ids) {
      const liste = [...new Set((ids || []).filter(Boolean))];
      if (!liste.length) return;
      this._dienst("fahrtenbuch_tankbelege_verwerfen", { id: liste.join(",") }).catch(() => {});
    }

    // Nach dem Speichern zurück zur Karte, falls die App inzwischen eine andere Ansicht zeigt
    _zurueckZurKarte() {
      const ziel = this._dlgPfad;
      this._dlgPfad = "";
      if (!ziel || this.isConnected || location.pathname + location.search === ziel) return;
      try {
        history.pushState(null, "", ziel);
        window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
      } catch (err) {
        /* egal */
      }
    }

    // ab 1.21.0 kein Fenster mehr: öffnet den blauen Bereich hinter dem Zahnrad über der Karte
    _einstellungenOeffnen() {
      PebsLeiste.oeffnen(this, "einst", true);
      const k = this._pl && this._pl.knoten;
      if (k) PebsPosition.zeigen(k.querySelector("#pl-einst") || k);
    }

    _dialogZeigen() {
      if (!this._dlgHost) {
        const host = document.createElement("div");
        host.setAttribute("data-fahrtenbuch", "dialog");
        const root = host.attachShadow({ mode: "open" });
        PebsLeeren.anbinden(root); // ✕ zum Leeren in allen Eingabe- und Suchfeldern
        PebsZoom.anbinden(root, { wahl: ".pebs-zb", min: 1 }); // Foto mit zwei Fingern größer ziehen
        root.addEventListener("click", (e) => this._dlgKlick(e));
        root.addEventListener("change", (e) => this._dlgFeld(e, true));
        root.addEventListener("input", (e) => this._dlgFeld(e, false));
        this._esc = (e) => {
          if (e.key === "Escape" && this._dlg && !this._dlg.busy) this._dialogZu();
        };
        document.addEventListener("keydown", this._esc);
        document.body.appendChild(host);
        this._dlgHost = host;
        this._dlgPfad = location.pathname + location.search;
      }
      this._dialogRender(true);
    }

    _dialogRender(oben) {
      if (!this._dlgHost || !this._dlg) return;
      const root = this._dlgHost.shadowRoot;
      const alteBox = root.querySelector(".box");
      const scroll = alteBox && !oben ? alteBox.scrollTop : 0;
      // Datumsauswahl passend zum hellen oder dunklen Design von Home Assistant
      this._dlgHost.style.colorScheme = this._hass.themes && this._hass.themes.darkMode ? "dark" : "light";
      root.innerHTML = `<style>${DIALOG_CSS}</style><div class="hg"><div class="box" role="dialog" aria-modal="true">${dialogHtml(this._dlg, this._modell())}</div></div>`;
      const box = root.querySelector(".box");
      if (box) box.scrollTop = scroll;
    }

    _dialogZu(abbruch = true) {
      const d = this._dlg;
      if (d) {
        this._belegFreigeben(d);
        if (abbruch && d.art === "tanken") {
          d.abgebrochen = true;
          this._belegeVerwerfen(d.hochgeladen);
        }
      }
      if (this._dlgHost) {
        this._dlgHost.remove();
        this._dlgHost = null;
      }
      if (this._esc) document.removeEventListener("keydown", this._esc);
      this._esc = null;
      this._dlg = null;
    }

    _dlgFeld(e, geaendert) {
      const wahl = e.composedPath().find((x) => x && x.dataset && x.dataset.datei);
      if (wahl) {
        if (geaendert && this._dlg) this._belegGewaehlt(wahl);
        return;
      }
      const el = e.composedPath().find((x) => x && x.dataset && (x.dataset.f || x.dataset.op));
      if (!el || !this._dlg) return;
      const d = this._dlg;
      const f = d.f;
      if (el.dataset.op) {
        f.ortpreise[el.dataset.op] = el.value;
        return;
      }
      const k = el.dataset.f;
      f[k] = el.type === "checkbox" ? el.checked : el.value;
      if (!geaendert && k === "preis") f.preisGetippt = true;
      if (!geaendert && k === "betrag") f.betragGetippt = true;
      if (k === "datum") f.datumGetippt = true;
      if (d.art === "tanken" && ["liter", "preis", "betrag"].includes(k)) {
        const h = this._dlgHost.shadowRoot.querySelector("[data-hinweis]");
        if (h) h.textContent = tankHinweis(f);
      }
      if (geaendert && (el.type === "checkbox" || k === "fahrer")) this._dialogRender(false);
    }

    _dlgKlick(e) {
      const el = e.composedPath().find((x) => x && x.dataset && x.dataset.a);
      if (!el || !this._dlg) return;
      const d = this._dlg;
      const a = el.dataset.a;
      const v = el.dataset.v;
      if (d.busy || el.disabled) return;
      if (a === "zu") this._dialogZu();
      else if (a === "beleg-assistent") {
        const t = d.e;
        const titel = t ? `Tankbeleg zur Tankung vom ${datumKurz(t.datum)}` : "Tankbeleg hochladen";
        this._dialogZu();
        this._zumAssistenten({ ansicht: "hochladen", ziel: "fahrtenbuch", titel });
      } else if (a === "fahrer") {
        d.f.fahrer = d.f.fahrer === v ? "" : v;
        this._dialogRender(false);
      } else if (a === "speichern") this._spDlg.speichern(el, () => this._speichern());
      else if (a === "loeschen") {
        d.schritt = "loeschen";
        d.fehler = "";
        this._dialogRender(true);
      } else if (a === "zurueck") {
        d.schritt = "form";
        d.fehler = "";
        this._dialogRender(true);
      } else if (a === "del") this._loeschen();
      else if (a === "trotzdem") this._spDlg.speichern(el, () => this._tankenSpeichern(true));
      else if (a === "korrigieren") {
        d.frage = "";
        this._dialogRender(false);
      } else if (a === "beleg-gross") {
        d.belegGross = !d.belegGross;
        this._belegAnzeigen(d);
      } else if (a === "beleg-weg") {
        if (d.beleg && d.beleg.id !== d.f.belegAlt && d.abgenommen) d.abgenommen.push(d.beleg.id);
        this._belegFreigeben(d);
        d.beleg = null;
        d.f.beleg = "";
        d.belegFehler = "";
        d.belegGross = false;
        this._belegAnzeigen(d);
      } else if (a === "beleg-uebernehmen" && d.beleg) {
        this._felderSetzen(d, belegWerteEintragen(d.f, d.beleg.werte, true, !d.e));
        d.belegEingetragen = true;
        this._belegAnzeigen(d);
      }
    }

    // ---- Tankbeleg ----

    _holen(pfad, init) {
      if (typeof this._hass.fetchWithAuth === "function") return this._hass.fetchWithAuth(pfad, init);
      const token = this._hass.auth && this._hass.auth.data && this._hass.auth.data.access_token;
      return fetch(pfad, { ...(init || {}), headers: { ...((init && init.headers) || {}), Authorization: `Bearer ${token}` } });
    }

    async _belegStand(id) {
      const r = await this._holen(`${BELEG_URL}/${encodeURIComponent(id)}/stand`);
      let j = {};
      try {
        j = await r.json();
      } catch (err) {
        /* keine JSON-Antwort */
      }
      if (!r.ok || !j.ok) throw new Error(j.fehler || `HTTP ${r.status}`);
      return j.beleg;
    }

    // Nur den Bereich „Beleg“ neu zeichnen – Eingaben (z. B. der km-Stand) behalten Fokus und Tastatur
    _belegAnzeigen(d) {
      if (this._dlg !== d || !this._dlgHost) return;
      const el = this._dlgHost.shadowRoot.querySelector("[data-beleg]");
      if (el) el.innerHTML = belegInnenHtml(d, this._modell());
      else this._dialogRender(false);
    }

    // Vom Beleg übernommene Werte in die Eingabefelder schreiben
    _felderSetzen(d, namen) {
      const root = this._dlg === d && this._dlgHost && this._dlgHost.shadowRoot;
      if (!root) return;
      for (const k of namen) {
        const el = root.querySelector(`[data-f="${k}"]`);
        if (el) el.value = d.f[k];
      }
      const h = root.querySelector("[data-hinweis]");
      if (h) h.textContent = tankHinweis(d.f);
    }

    _belegFreigeben(d) {
      if (d && d.beleg && d.beleg.vorschau) {
        try {
          URL.revokeObjectURL(d.beleg.vorschau);
        } catch (err) {
          /* egal */
        }
        d.beleg.vorschau = "";
      }
    }

    // Vorschau (Foto) bzw. Link (PDF) holen
    async _belegBild(d, b) {
      try {
        if (b.typ === "application/pdf") {
          const r = await this._hass.callWS({ type: "auth/sign_path", path: `${BELEG_URL}/${encodeURIComponent(b.id)}`, expires: 3600 });
          if (this._dlg === d && d.beleg === b) b.link = r.path;
        } else if (/^image\//.test(b.typ || "") && !b.vorschau) {
          const r = await this._holen(`${BELEG_URL}/${encodeURIComponent(b.id)}`);
          if (!r.ok) return;
          const blob = await r.blob();
          if (this._dlg === d && d.beleg === b) b.vorschau = URL.createObjectURL(blob);
        }
      } catch (err) {
        /* ohne Vorschau weiter */
      }
      this._belegAnzeigen(d);
    }

    // Tankung mit Beleg geöffnet: Stand und Vorschau holen, ggf. weiter auf Paperless warten
    async _belegLaden(d) {
      const b = d.beleg;
      try {
        Object.assign(b, await this._belegStand(b.id));
      } catch (err) {
        if (this._dlg !== d || d.beleg !== b) return;
        b.status = "fehler";
        b.fehler = "Beleg nicht abrufbar: " + fehlerText(err) + ".";
      }
      if (this._dlg !== d || d.beleg !== b) return;
      this._belegAnzeigen(d);
      if (b.status !== "fehler" || b.typ) this._belegBild(d, b);
      if (["senden", "lesen"].includes(b.status)) this._belegVerfolgen(d);
    }

    _belegGewaehlt(el) {
      const d = this._dlg;
      const datei = el.files && el.files[0];
      if (!d || !datei || d.belegLaedt) return;
      d.belegLaedt = true;
      d.belegFehler = "";
      this._belegAnzeigen(d);
      d.belegHochladen = (async () => {
        let b = null;
        try {
          const klein = await bildVerkleinern(datei);
          const fd = new FormData();
          fd.append("datei", klein, klein.name || datei.name || "tankbeleg");
          fd.append("datum", String(d.f.datum || ""));
          const r = await this._holen(BELEG_URL, { method: "POST", body: fd });
          let j = {};
          try {
            j = await r.json();
          } catch (err) {
            /* keine JSON-Antwort */
          }
          if (!r.ok || !j.ok || !j.beleg) throw new Error(j.fehler || `HTTP ${r.status}`);
          b = { ...j.beleg, vorschau: /^image\//.test(klein.type || "") ? URL.createObjectURL(klein) : "" };
        } catch (err) {
          d.belegFehler = "Beleg nicht hochgeladen: " + fehlerText(err);
        }
        d.belegLaedt = false;
        d.belegHochladen = null;
        if (b && d.hochgeladen) d.hochgeladen.push(b.id);
        if (this._dlg !== d) {
          if (b && b.vorschau) URL.revokeObjectURL(b.vorschau);
          if (b && d.abgebrochen) this._belegeVerwerfen([b.id]);
          return;
        }
        if (b) {
          this._belegFreigeben(d);
          d.beleg = b;
          d.f.beleg = b.id;
          d.belegGross = false;
          d.belegEingetragen = false;
        }
        this._belegAnzeigen(d);
        if (b && b.typ === "application/pdf") this._belegBild(d, b);
        if (b && ["senden", "lesen"].includes(b.status)) this._belegVerfolgen(d);
      })();
    }

    // Auf Paperless warten (höchstens 6 Minuten, solange die Maske offen ist); fertig → Werte in die Maske
    async _belegVerfolgen(d) {
      const b = d.beleg;
      if (!b || b.verfolgt) return;
      b.verfolgt = true;
      const bis = Date.now() + 6 * 60 * 1000;
      let vorher = b.status;
      while (this._dlg === d && d.beleg === b && ["senden", "lesen"].includes(b.status) && Date.now() < bis) {
        await new Promise((ok) => setTimeout(ok, 2500));
        if (this._dlg !== d || d.beleg !== b) return;
        try {
          Object.assign(b, await this._belegStand(b.id));
        } catch (err) {
          /* nächster Versuch */
        }
        if (b.status !== vorher) {
          vorher = b.status;
          if (b.status !== "fertig") this._belegAnzeigen(d);
        }
      }
      b.verfolgt = false;
      if (this._dlg !== d || d.beleg !== b) return;
      if (b.status === "fertig") {
        const geaendert = belegWerteEintragen(d.f, b.werte, false, !d.e);
        if (geaendert.length) {
          d.belegEingetragen = true;
          this._felderSetzen(d, geaendert);
        }
      }
      this._belegAnzeigen(d);
    }

    _beschaeftigt(an) {
      if (!this._dlg) return;
      this._dlg.busy = an;
      if (an) this._dlg.fehler = "";
      this._dialogRender(false);
    }

    // Fehler im Dialog zeigen; gibt false zurück (= nicht gespeichert, für die Rückmeldung am Knopf)
    _dlgFehler(text) {
      if (!this._dlg) return false;
      this._dlg.busy = false;
      this._dlg.fehler = text;
      this._dialogRender(false);
      return false;
    }

    _nachAenderung(text) {
      this._dialogZu(false);
      this._zurueckZurKarte();
      this._melden(text);
      this._laden();
    }

    async _pruefe(antwort) {
      if (!antwort || antwort.ok === false) throw new Error((antwort && antwort.fehler) || "keine Antwort");
      return antwort;
    }

    // ---- Speichern ----

    // Ergebnis für die Rückmeldung am Knopf: true = gespeichert, false = nicht (Grund im Dialog), null = Rückfrage
    _speichern() {
      const art = this._dlg.art;
      if (art === "fahrt") return this._fahrtSpeichern();
      if (art === "ladung") return this._ladungSpeichern();
      if (art === "tanken") return this._tankenSpeichern(false);
      return false;
    }

    async _fahrtSpeichern() {
      const d = this._dlg;
      const f = d.e;
      const x = d.f;
      const von = String(x.von || "").trim();
      const nach = String(x.nach || "").trim();
      if ((x.vonMerken && !von) || (x.nachMerken && !nach)) return this._dlgFehler("Zum Merken bitte einen Namen eintragen.");
      this._beschaeftigt(true);
      try {
        if (x.vonMerken) await this._pruefe(await this._dienst("fahrtenbuch_ort_benennen", { lat: f.von_lat, lon: f.von_lon, name: von, radius: 150 }));
        if (x.nachMerken) await this._pruefe(await this._dienst("fahrtenbuch_ort_benennen", { lat: f.nach_lat, lon: f.nach_lon, name: nach, radius: 150 }));
        await this._pruefe(await this._dienst("fahrtenbuch_aendern", {
          art: "fahrt", id: f.id, von_name: x.vonMerken ? "" : von, nach_name: x.nachMerken ? "" : nach,
          fahrer: String(x.fahrer || "").trim(), notiz: String(x.notiz || "").trim(),
        }));
        this._nachAenderung(x.vonMerken || x.nachMerken ? "Gespeichert – der Name gilt jetzt für alle Fahrten an diesem Ort" : "Fahrt gespeichert");
        return true;
      } catch (err) {
        return this._dlgFehler("Nicht gespeichert: " + fehlerText(err));
      }
    }

    async _ladungSpeichern() {
      const d = this._dlg;
      const l = d.e;
      const x = d.f;
      const name = String(x.ort || "").trim();
      const kwh = zahlLesen(x.kwh);
      const preis = zahlLesen(x.preis);
      const betrag = zahlLesen(x.betrag);
      if ([kwh, preis, betrag].some((z) => Number.isNaN(z) || (z !== null && z < 0))) return this._dlgFehler("Bitte Zahlen eintragen, z. B. 0,59.");
      if (x.ortMerken && !name) return this._dlgFehler("Zum Merken bitte einen Namen für den Ort eintragen.");
      if (x.preisMerken && preis === null) return this._dlgFehler("Zum Merken bitte einen Preis je kWh eintragen.");
      this._beschaeftigt(true);
      try {
        if (x.ortMerken) {
          const o = { lat: l.lat, lon: l.lon, name, radius: 150 };
          if (x.preisMerken) o.preis_kwh = preis;
          await this._pruefe(await this._dienst("fahrtenbuch_ort_benennen", o));
        }
        const daten = {
          art: "ladung", id: l.id, ort_name: x.ortMerken ? "" : name, notiz: String(x.notiz || "").trim(),
          kwh: kwh === null ? "" : String(kwh), betrag: betrag === null ? "" : String(betrag),
        };
        if (x.ortMerken && x.preisMerken) daten.preis_kwh = "";
        else {
          daten.preis_kwh = preis === null ? "" : String(preis);
          if (x.preisMerken) daten.preis_merken = true;
        }
        await this._pruefe(await this._dienst("fahrtenbuch_aendern", daten));
        this._nachAenderung(x.preisMerken ? "Gespeichert – der Preis gilt jetzt für alle Ladungen an diesem Ort" : "Ladung gespeichert");
        return true;
      } catch (err) {
        return this._dlgFehler("Nicht gespeichert: " + fehlerText(err));
      }
    }

    async _tankenSpeichern(trotzdem) {
      const d = this._dlg;
      if (d.belegHochladen) {
        // erst den Beleg fertig hochladen, damit er mit der Tankung gespeichert wird
        this._beschaeftigt(true);
        await d.belegHochladen;
        if (this._dlg !== d) return null;
        d.busy = false;
      }
      const erg = tankDaten(d.f);
      if (erg.fehler) return this._dlgFehler(erg.fehler);
      if (trotzdem) erg.daten.trotzdem = true;
      this._beschaeftigt(true);
      try {
        const r = await this._dienst("fahrtenbuch_tanken", erg.daten);
        if (r && r.frage) {
          if (!this._dlg) return null;
          d.busy = false;
          d.frage = r.fehler || "Bitte prüfen.";
          this._dialogRender(false);
          return null;
        }
        await this._pruefe(r);
        const gespeichert = d.f.beleg || "";
        this._belegeVerwerfen([...(d.hochgeladen || []), ...(d.abgenommen || [])].filter((x) => x !== gespeichert && x !== d.f.belegAlt));
        const t = r.tankung;
        let text = "Tankung gespeichert";
        if (t && t.luecke && t.luecke.status === "offen") text += " – davor fehlt vermutlich ein Tankbeleg";
        if (t && istZahl(t.l100)) text += ` – ${zahl(t.l100, 1)}${NB}l/100${NB}km`;
        this._nachAenderung(text);
        return true;
      } catch (err) {
        return this._dlgFehler("Nicht gespeichert: " + fehlerText(err));
      }
    }

    async _einstellungenSpeichern() {
      const d = this._es;
      const x = d.f;
      const daten = this._daten;
      const sonne = zahlLesen(x.sonne);
      if (sonne === null || Number.isNaN(sonne) || sonne < 0 || sonne > 100) return this._esFehler("Sonnenstrom: bitte einen Wert in ct/kWh eintragen, z. B. 8.");
      const ortAenderungen = [];
      for (const p of daten.ortpreise || []) {
        const neu = String(x.ortpreise[p.key] ?? "").trim();
        if (neu === feldWert(p.preis_kwh)) continue;
        const z = zahlLesen(neu);
        if (Number.isNaN(z) || (z !== null && z < 0)) return this._esFehler(`Preis für ${p.name}: bitte eine Zahl eintragen, z. B. 0,59.`);
        ortAenderungen.push({ ortpreis_key: p.key, ortpreis: z === null ? "" : String(z) });
      }
      const osmNeu = !!x.osm && !(daten.einstellungen || {}).adressen_osm;
      this._esBusy(true);
      try {
        await this._pruefe(await this._dienst("fahrtenbuch_einstellungen", { sonne_ct: sonne, adressen_osm: !!x.osm }));
        for (const a of ortAenderungen) await this._pruefe(await this._dienst("fahrtenbuch_einstellungen", a));
        // der Bereich bleibt offen und zeigt nach dem Laden wieder den gespeicherten Stand
        this._es = null;
        this._esGeaendert = false;
        this._melden(osmNeu ? "Gespeichert – Adressen werden im Hintergrund nachgeschlagen" : "Einstellungen gespeichert");
        await this._laden();
        return true;
      } catch (err) {
        return this._esFehler("Nicht gespeichert: " + fehlerText(err));
      }
    }

    async _loeschen() {
      const d = this._dlg;
      const art = d.art === "tanken" ? "tankung" : d.art;
      this._beschaeftigt(true);
      try {
        await this._pruefe(await this._dienst("fahrtenbuch_loeschen", { art, id: d.e.id }));
        this._nachAenderung(art === "fahrt" ? "Fahrt gelöscht" : art === "ladung" ? "Ladung gelöscht" : "Tankung gelöscht");
      } catch (err) {
        this._dlgFehler("Nicht gelöscht: " + fehlerText(err));
      }
    }

    async _ortLoeschen(id) {
      this._esBusy(true);
      try {
        await this._pruefe(await this._dienst("fahrtenbuch_loeschen", { art: "ort", id }));
        if (!this._es) return;
        this._es.ortLoeschen = "";
        this._es.info = "Ort gelöscht – betroffene Einträge zeigen wieder den automatischen Namen.";
        this._es.busy = false;
        await this._laden();
      } catch (err) {
        this._esFehler("Nicht gelöscht: " + fehlerText(err));
      }
    }

    async _nachtragen() {
      const d = this._es;
      d.nachtragen = true;
      this._esBusy(true);
      try {
        const r = await this._pruefe(await this._dienst("fahrtenbuch_nachtragen", { tage: 10 }));
        if (!this._es) return;
        d.nachtragen = false;
        d.busy = false;
        const n = (Number(r.fahrten) || 0) + (Number(r.ladungen) || 0);
        d.info = n ? `${r.fahrten} Fahrt(en) und ${r.ladungen} Ladung(en) nachgetragen.` : "Nichts gefehlt – alles schon im Fahrtenbuch.";
        await this._laden();
      } catch (err) {
        d.nachtragen = false;
        this._esFehler("Nachtragen fehlgeschlagen: " + fehlerText(err));
      }
    }
  }

  customElements.define("fahrtenbuch-karte", FahrtenbuchKarte);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "fahrtenbuch-karte",
    name: "peBs Fahrtenbuch",
    description: "Fahrtenbuch mit Verbrauch: Fahrten und Ladungen des E-Autos automatisch, Tankungen des Verbrenners von Hand (mit Beleg), Kostenvergleich.",
    preview: false,
  });
  console.info(`%c FAHRTENBUCH-KARTE %c ${FBK_VERSION} `, "background:#2a78d6;color:#fff", "background:#ddd;color:#000");
}
