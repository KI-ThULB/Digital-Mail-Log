/**
 * Spracheingabe, ausschließlich auf dem Gerät (E20).
 *
 * Zwei Teile:
 *
 * * ``zerlegeDiktat`` und Hilfen: reine Funktionen, die gesprochenen Text auf
 *   die Felder verteilen. Ohne Browser prüfbar.
 * * ``sprachStatus``, ``spracheEinrichten``, ``hoere``: die Spracherkennung
 *   des Browsers, aber nur mit ``processLocally``. Bietet der Browser keine
 *   Erkennung auf dem Gerät, gibt es keine Spracheingabe. Ein Ausweichen auf
 *   die Server des Herstellers ist ausgeschlossen, denn genau das war der
 *   Grund für E05.
 *
 * Gesprochen wird mit Schlüsselwörtern: „Eingang. Absender Musterverlag,
 * Beispielweg 3, 99423 Weimar. Empfänger Erwerbung. Art Paket. Inhalt
 * Zeitschriften.“ Die Zuordnung folgt allein den genannten Wörtern. Was vor
 * dem ersten Schlüsselwort steht, wird nicht geraten, sondern als nicht
 * zugeordnet gemeldet.
 */

import { parseSeite } from './adressen.js';

export const SPRACHE = 'de-DE';

/** Schlüsselwörter und das Feld, das sie einleiten. Nur ganze Wörter. */
const SCHLUESSEL = [
  ['absender', 'absender(?:in)?'],
  ['empfaenger', 'empf(?:ä|ae)nger(?:in)?'],
  ['art', 'sendungsart|art'],
  ['beschreibung', 'inhalt|beschreibung'],
  ['porto', 'porto'],
  ['psp', 'psp(?:[\\s-]?element)?'],
];

const MUSTER = new RegExp(
  `(?<![\\p{L}\\p{N}])(${SCHLUESSEL.map(([, m]) => `(?:${m})`).join('|')})(?![\\p{L}\\p{N}])`,
  'giu',
);

const RICHTUNG = /^\s*(post)?(eingang|ausgang)(?![\p{L}\p{N}])[\s.,:;]*/iu;

/** Satzzeichen am Rand eines gesprochenen Werts gehören nicht dazu. */
function saeubere(wert) {
  return (wert || '')
    .replace(/^[\s.,:;–-]+/u, '')
    .replace(/[\s.,:;–-]+$/u, '')
    .trim();
}

/**
 * Fügt einzeln gesprochene Ziffern zusammen: „0 7 7 4 9 Jena“ wird zu
 * „07749 Jena“. Die Erkennung schreibt eine diktierte Postleitzahl je nach
 * Sprechweise als Zahl oder als Folge einzelner Ziffern.
 */
export function fuegeZiffernZusammen(text) {
  return (text || '').replace(/(?<!\d)\d(?: \d){3,}(?!\d)/g, (folge) => folge.replace(/ /g, ''));
}

/** Ordnet eine gesprochene Sendungsart der Liste zu, sonst bleibt sie, wie sie ist. */
export function ordneArtZu(wert, arten = []) {
  const text = saeubere(wert);
  const klein = text.toLowerCase();
  const gleich = arten.find((art) => art.toLowerCase() === klein);
  if (gleich) return gleich;
  // „Einschreiben mit Rückschein“ trifft die längste passende Art.
  const passend = [...arten]
    .sort((a, b) => b.length - a.length)
    .find((art) => art.toLowerCase().split(' ').every((wort) => klein.includes(wort)));
  return passend || text;
}

/**
 * Macht aus einem gesprochenen Betrag die Schreibweise des Portofelds.
 * „1,80 Euro“, „1.80 €“, „1 Euro 80“ und „80 Cent“ ergeben „1,80“ bzw.
 * „0,80“. Unverständliches ergibt ``null``, es wird nichts geraten.
 */
export function portoAusDiktat(wert) {
  const text = saeubere(wert).replace(/€/g, ' Euro ').replace(/\s+/g, ' ').trim();
  let treffer = text.match(/^(\d{1,9}) ?Euro ?(?:und )?(\d{1,2})(?: ?(?:Cent|ct))?$/i);
  if (treffer) return `${treffer[1]},${treffer[2].padStart(2, '0')}`;
  treffer = text.match(/^(\d{1,9})(?:[,.](\d{1,2}))? ?(?:Euro|EUR)?$/i);
  if (treffer) return treffer[2] ? `${treffer[1]},${treffer[2].padEnd(2, '0')}` : treffer[1];
  treffer = text.match(/^(\d{1,2}) ?(?:Cent|ct)$/i);
  if (treffer) return `0,${treffer[1].padStart(2, '0')}`;
  return null;
}

/**
 * Verteilt ein gesprochenes Diktat auf die Felder.
 *
 * @param {string} text  was die Erkennung gehört hat
 * @param {string[]} arten  bekannte Sendungsarten
 * @returns {{richtung:string, absender:string, empfaenger:string, art:string,
 *            beschreibung:string, porto:string, portoRoh:string, psp:string,
 *            unzugeordnet:string, doppelt:string[]}}
 */
export function zerlegeDiktat(text, arten = []) {
  const ergebnis = {
    richtung: '', absender: '', empfaenger: '', art: '', beschreibung: '',
    porto: '', portoRoh: '', psp: '', unzugeordnet: '', doppelt: [],
  };
  let rest = fuegeZiffernZusammen((text || '').replace(/\s+/g, ' ').trim());
  const richtung = rest.match(RICHTUNG);
  if (richtung) {
    ergebnis.richtung = richtung[2].toLowerCase() === 'eingang' ? 'incoming' : 'outgoing';
    rest = rest.slice(richtung[0].length);
  }

  const treffer = [...rest.matchAll(MUSTER)];
  ergebnis.unzugeordnet = saeubere(treffer.length ? rest.slice(0, treffer[0].index) : rest);
  treffer.forEach((fund, i) => {
    const wort = fund[1].toLowerCase();
    const [feld] = SCHLUESSEL.find(([, m]) => new RegExp(`^(?:${m})$`, 'iu').test(wort));
    const ende = i + 1 < treffer.length ? treffer[i + 1].index : rest.length;
    const wert = saeubere(rest.slice(fund.index + fund[0].length, ende));
    if (!wert) return;
    // Wird ein Feld zweimal genannt, gilt die erste Nennung. Die zweite wird
    // gemeldet, damit niemand glaubt, sie sei übernommen.
    if (feld === 'porto' ? ergebnis.portoRoh : ergebnis[feld]) {
      ergebnis.doppelt.push(fund[1]);
      return;
    }
    if (feld === 'art') ergebnis.art = ordneArtZu(wert, arten);
    else if (feld === 'porto') {
      ergebnis.portoRoh = wert;
      ergebnis.porto = portoAusDiktat(wert) || '';
    } else ergebnis[feld] = wert;
  });
  return ergebnis;
}

/**
 * Macht aus dem Gesprochenen für eine Seite die Felder Name, Organisation,
 * Anschrift.
 *
 * Mit Postleitzahl oder Straße ist es eine Anschrift und geht durch dieselbe
 * Zerlegung wie eingefügter Text. Ohne beides ist es ein Name: „Erwerbung“
 * oder „Musterverlag“. Er kommt ins Feld „Name“, und die Kontaktvorschläge
 * greifen wie beim Tippen.
 */
export function seiteAusDiktat(text) {
  const wert = fuegeZiffernZusammen(saeubere(text));
  const zerlegt = parseSeite(wert);
  if (zerlegt.postalCode || zerlegt.street) return zerlegt;
  return { ...zerlegt, person: wert, organisation: '', address: '' };
}

/* ------------------------------------------------------------------ *
 * Spracherkennung des Browsers, nur auf dem Gerät
 * ------------------------------------------------------------------ */

function erkennerKlasse() {
  if (typeof window === 'undefined') return null;
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

/**
 * Steht Spracherkennung auf dem Gerät bereit?
 *
 * @returns {Promise<'available'|'downloadable'|'downloading'|'unavailable'>}
 *          Ohne ``available()`` kennt der Browser keine Erkennung auf dem
 *          Gerät und schickte den Ton an seinen Hersteller. Dann gilt sie als
 *          nicht vorhanden.
 */
export async function sprachStatus() {
  const Klasse = erkennerKlasse();
  if (!Klasse || typeof Klasse.available !== 'function') return 'unavailable';
  if (!('processLocally' in Klasse.prototype)) return 'unavailable';
  const waechter = absturzWaechter();
  if (!waechter.darfPruefen()) return 'unavailable';
  waechter.beginne();
  try {
    return await Klasse.available({ langs: [SPRACHE], processLocally: true });
  } catch {
    return 'unavailable';
  } finally {
    waechter.beende();
  }
}

/**
 * Schutz vor einem Browser, der beim Prüfen der Spracherkennung abstürzt.
 *
 * Anlass: Das Chromium der Browsertests (Fassung 141, ohne Bildschirm) bringt
 * die ganze Seite zum Absturz, sobald ``available()`` mit ``processLocally``
 * gerufen wird. Ein Browser mit diesem Fehler machte die App bei jedem Start
 * unbenutzbar. Deshalb wird vor der Prüfung vermerkt, dass sie läuft. Steht
 * der Vermerk beim nächsten Start noch da, ist der Browser dabei abgestürzt,
 * und für diese Browserfassung gibt es keine Spracheingabe. Nach einer
 * Aktualisierung des Browsers wird es erneut versucht.
 */
export const WAECHTER_SCHLUESSEL = 'postbuch.sprachpruefung';

export function absturzWaechter(speicher = globalThis.localStorage, kennung = globalThis.navigator?.userAgent || '') {
  const lies = () => {
    try {
      return speicher?.getItem(WAECHTER_SCHLUESSEL) || '';
    } catch {
      return '';
    }
  };
  const schreibe = (wert) => {
    try {
      if (wert) speicher?.setItem(WAECHTER_SCHLUESSEL, wert);
      else speicher?.removeItem(WAECHTER_SCHLUESSEL);
    } catch {
      /* Ohne Speicher kein Schutz, aber auch kein Fehler. */
    }
  };
  return {
    darfPruefen() {
      const stand = lies();
      if (stand === `laeuft:${kennung}`) {
        schreibe(`abgestuerzt:${kennung}`);
        return false;
      }
      return stand !== `abgestuerzt:${kennung}`;
    },
    beginne: () => schreibe(`laeuft:${kennung}`),
    beende: () => schreibe(''),
  };
}

/** Lädt das deutsche Sprachpaket auf das Gerät. Der Ton bleibt dabei unberührt. */
export async function spracheEinrichten() {
  const Klasse = erkennerKlasse();
  if (!Klasse || typeof Klasse.install !== 'function') return false;
  try {
    return Boolean(await Klasse.install({ langs: [SPRACHE], processLocally: true }));
  } catch {
    return false;
  }
}

const FEHLERTEXT = {
  'not-allowed': 'Das Mikrofon ist nicht freigegeben.',
  'service-not-allowed': 'Das Mikrofon ist nicht freigegeben.',
  'audio-capture': 'Kein Mikrofon gefunden.',
  'no-speech': 'Es war nichts zu hören.',
  'language-not-supported': 'Deutsch ist auf diesem Gerät nicht eingerichtet.',
  aborted: 'Abgebrochen.',
};

/**
 * Hört zu, bis ``beenden()`` gerufen wird oder die Erkennung von selbst endet.
 *
 * @param onZwischenstand  erhält den bisher gehörten Text, auch Vorläufiges
 * @returns {{ergebnis: Promise<string>, beenden: () => void}}
 *          ``ergebnis`` scheitert mit einer lesbaren Meldung.
 */
export function hoere(onZwischenstand = () => {}) {
  const Klasse = erkennerKlasse();
  const erkenner = new Klasse();
  // Ohne diese Eigenschaft ginge der Ton an den Hersteller. Dann lieber nicht.
  if (!('processLocally' in erkenner)) throw new Error('Keine Spracherkennung auf dem Gerät.');
  erkenner.processLocally = true;
  erkenner.lang = SPRACHE;
  erkenner.continuous = true;
  erkenner.interimResults = true;
  erkenner.maxAlternatives = 1;

  let endgueltig = '';
  let fehler = null;
  const ergebnis = new Promise((fertig, scheitern) => {
    erkenner.onresult = (ereignis) => {
      let vorlaeufig = '';
      for (let i = ereignis.resultIndex; i < ereignis.results.length; i += 1) {
        const teil = ereignis.results[i][0].transcript;
        if (ereignis.results[i].isFinal) endgueltig += `${endgueltig ? ' ' : ''}${teil.trim()}`;
        else vorlaeufig += teil;
      }
      onZwischenstand(`${endgueltig} ${vorlaeufig}`.trim());
    };
    erkenner.onerror = (ereignis) => {
      fehler = FEHLERTEXT[ereignis.error] || `Spracherkennung gescheitert (${ereignis.error}).`;
    };
    erkenner.onend = () => {
      if (fehler && !endgueltig) scheitern(new Error(fehler));
      else fertig(endgueltig.trim());
    };
  });
  erkenner.start();
  return { ergebnis, beenden: () => erkenner.stop() };
}
