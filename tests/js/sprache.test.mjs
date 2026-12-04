/**
 * Tests der Spracheingabe: Verteilung des Gesprochenen auf die Felder.
 *
 * Ausführen: node --test tests/js/*.mjs
 *
 * Geprüft wird nur, was aus einem gehörten Text wird. Ob die Erkennung des
 * Browsers richtig hört, zeigt allein das Gerät. Alle Angaben sind erfunden.
 */

import test from 'node:test';
import assert from 'node:assert/strict';

import {
  zerlegeDiktat,
  seiteAusDiktat,
  portoAusDiktat,
  ordneArtZu,
  fuegeZiffernZusammen,
  absturzWaechter,
  WAECHTER_SCHLUESSEL,
} from '../../web/js/sprache.js';

const ARTEN = ['Brief', 'Päckchen', 'Paket', 'Einschreiben', 'Einschreiben Rückschein', 'Kurier', 'Wertsendung', 'Sonstige'];

test('Ganze Sendung mit allen Schlüsselwörtern', () => {
  const d = zerlegeDiktat(
    'Eingang. Absender Musterverlag GmbH, Beispielweg 3, 99423 Weimar. Empfänger Erwerbung. Art Paket. Inhalt Zeitschriften.',
    ARTEN,
  );
  assert.equal(d.richtung, 'incoming');
  assert.equal(d.absender, 'Musterverlag GmbH, Beispielweg 3, 99423 Weimar');
  assert.equal(d.empfaenger, 'Erwerbung');
  assert.equal(d.art, 'Paket');
  assert.equal(d.beschreibung, 'Zeitschriften');
  assert.equal(d.unzugeordnet, '');
});

test('Ausgang mit Porto und PSP-Element, Reihenfolge beliebig', () => {
  const d = zerlegeDiktat(
    'Postausgang Empfängerin Erika Musterfrau, Ahornweg 14, 07749 Jena Absender Erwerbung Porto 1 Euro 80 PSP-Element 001.A-02 Art Einschreiben mit Rückschein',
    ARTEN,
  );
  assert.equal(d.richtung, 'outgoing');
  assert.equal(d.empfaenger, 'Erika Musterfrau, Ahornweg 14, 07749 Jena');
  assert.equal(d.absender, 'Erwerbung');
  assert.equal(d.porto, '1,80');
  assert.equal(d.psp, '001.A-02');
  assert.equal(d.art, 'Einschreiben Rückschein');
});

test('Ohne Schlüsselwort wird nichts zugeordnet', () => {
  const d = zerlegeDiktat('Musterverlag Weimar an die Erwerbung', ARTEN);
  assert.equal(d.absender, '');
  assert.equal(d.empfaenger, '');
  assert.equal(d.unzugeordnet, 'Musterverlag Weimar an die Erwerbung');
});

test('Wörter, die ein Schlüsselwort nur enthalten, sind keines', () => {
  const d = zerlegeDiktat('Absender Kunstverlag Artemis. Inhalt Eingangsrechnung und Portokasse', ARTEN);
  assert.equal(d.absender, 'Kunstverlag Artemis');
  assert.equal(d.beschreibung, 'Eingangsrechnung und Portokasse');
  assert.equal(d.richtung, '');
});

test('Doppelte Nennung: die erste gilt, die zweite wird gemeldet', () => {
  const d = zerlegeDiktat('Absender Musterverlag Empfänger Erwerbung Absender Beispielhaus', ARTEN);
  assert.equal(d.absender, 'Musterverlag');
  assert.deepEqual(d.doppelt, ['Absender']);
});

test('Gesprochene Beträge', () => {
  assert.equal(portoAusDiktat('1,80 Euro'), '1,80');
  assert.equal(portoAusDiktat('1.80 €'), '1,80');
  assert.equal(portoAusDiktat('2 Euro 5'), '2,05');
  assert.equal(portoAusDiktat('80 Cent'), '0,80');
  assert.equal(portoAusDiktat('3 Euro'), '3');
  assert.equal(portoAusDiktat('0'), '0');
  assert.equal(portoAusDiktat('1,8'), '1,80');
  assert.equal(portoAusDiktat('ungefähr drei'), null);
});

test('Sendungsart wird der Liste zugeordnet', () => {
  assert.equal(ordneArtZu('paket', ARTEN), 'Paket');
  assert.equal(ordneArtZu('Einschreiben mit Rückschein', ARTEN), 'Einschreiben Rückschein');
  assert.equal(ordneArtZu('Rohrpost', ARTEN), 'Rohrpost');
});

test('Einzeln gesprochene Ziffern werden zur Postleitzahl', () => {
  assert.equal(fuegeZiffernZusammen('Ahornweg 14, 0 7 7 4 9 Jena'), 'Ahornweg 14, 07749 Jena');
  // Hausnummer und Postleitzahl bleiben getrennt.
  assert.equal(fuegeZiffernZusammen('Ahornweg 3 07749 Jena'), 'Ahornweg 3 07749 Jena');
});

test('Eine Seite: Anschrift wird zerlegt, ein bloßer Name kommt ins Namensfeld', () => {
  const anschrift = seiteAusDiktat('Musterverlag GmbH, Beispielweg 3, 9 9 4 2 3 Weimar');
  assert.equal(anschrift.organisation, 'Musterverlag GmbH');
  assert.equal(anschrift.street, 'Beispielweg 3');
  assert.equal(anschrift.postalCode, '99423');
  assert.equal(anschrift.address, 'Musterverlag GmbH\nBeispielweg 3\n99423 Weimar');

  const name = seiteAusDiktat('Erwerbung.');
  assert.equal(name.person, 'Erwerbung');
  assert.equal(name.address, '');
});

test('Nach einem Absturz beim Prüfen wird für diese Browserfassung nicht mehr geprüft', () => {
  const ablage = new Map();
  const speicher = {
    getItem: (k) => ablage.get(k) ?? null,
    setItem: (k, v) => ablage.set(k, v),
    removeItem: (k) => ablage.delete(k),
  };
  const erster = absturzWaechter(speicher, 'Chrome 141');
  assert.equal(erster.darfPruefen(), true);
  erster.beginne();
  // Hier stürzt der Browser ab: ``beende`` wird nie gerufen.
  const zweiter = absturzWaechter(speicher, 'Chrome 141');
  assert.equal(zweiter.darfPruefen(), false);
  assert.equal(ablage.get(WAECHTER_SCHLUESSEL), 'abgestuerzt:Chrome 141');
  assert.equal(absturzWaechter(speicher, 'Chrome 141').darfPruefen(), false);
  // Nach einer Aktualisierung des Browsers wird es erneut versucht.
  const neu = absturzWaechter(speicher, 'Chrome 142');
  assert.equal(neu.darfPruefen(), true);
  neu.beginne();
  neu.beende();
  assert.equal(ablage.has(WAECHTER_SCHLUESSEL), false);
});
