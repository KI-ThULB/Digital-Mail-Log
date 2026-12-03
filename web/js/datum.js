/**
 * Plausibilität des Sendungsdatums.
 *
 * Anlass: Ein vertipptes Jahr (2062 statt 2026) oder ein vom Kalender
 * übernommener falscher Tag fiel bisher erst in der Auswertung auf. Die
 * Prüfung schlägt vor, statt abzuweisen: Nachträge aus dem Vorjahr und
 * angekündigte Sendungen sind möglich und bleiben speicherbar.
 *
 * Gerechnet wird mit Kalendertagen in UTC, damit die Umstellung auf Sommerzeit
 * keinen Tag verschluckt.
 */

export const TAGE_ZUKUNFT = 30;

function alsTag(iso) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || '');
  if (!match) return null;
  const [, jahr, monat, tag] = match.map(Number);
  const wert = Date.UTC(jahr, monat - 1, tag);
  const probe = new Date(wert);
  // 2026-02-30 gibt es nicht. Date.UTC machte daraus stillschweigend März.
  if (probe.getUTCMonth() !== monat - 1 || probe.getUTCDate() !== tag) return null;
  return { wert, jahr, monat, tag };
}

/**
 * @param {string} datum Sendungsdatum als JJJJ-MM-TT
 * @param {string} heute heutiges Datum als JJJJ-MM-TT
 * @returns {string|null} Hinweistext oder ``null``, wenn nichts auffällt.
 */
export function pruefeSendungsdatum(datum, heute) {
  const d = alsTag(datum);
  const h = alsTag(heute);
  if (!d || !h) return null;
  const tage = Math.round((d.wert - h.wert) / 86400000);
  if (tage > TAGE_ZUKUNFT) {
    return `Das Sendungsdatum liegt ${tage} Tage in der Zukunft. Bitte das Jahr prüfen.`;
  }
  // Ein Jahr zurück nach dem Kalender, nicht 365 Tage: über einen 29. Februar
  // hinweg wäre sonst der Jahrestag schon „zu alt“.
  const grenze = Date.UTC(h.jahr - 1, h.monat - 1, h.tag);
  if (d.wert < grenze) {
    return 'Das Sendungsdatum liegt mehr als ein Jahr zurück. Bitte das Jahr prüfen.';
  }
  return null;
}
