/**
 * Plausibilität des Sendungsdatums: Hinweis statt Abweisung.
 *
 * Ausführen: node --test "tests/js/*.test.mjs"
 */

import test from 'node:test';
import assert from 'node:assert/strict';

import { pruefeSendungsdatum } from '../../web/js/datum.js';

const HEUTE = '2026-12-03';

test('heute, gestern und bald sind unauffällig', () => {
  for (const datum of ['2026-12-03', '2026-12-02', '2027-01-02', '2025-12-03']) {
    assert.equal(pruefeSendungsdatum(datum, HEUTE), null, datum);
  }
});

test('mehr als 30 Tage voraus wird angemerkt', () => {
  assert.equal(pruefeSendungsdatum('2027-01-02', HEUTE), null, 'genau 30 Tage');
  assert.match(pruefeSendungsdatum('2027-01-03', HEUTE), /31 Tage in der Zukunft/);
  assert.match(pruefeSendungsdatum('2062-12-03', HEUTE), /Jahr prüfen/, 'vertauschte Ziffern');
});

test('mehr als ein Jahr zurück wird angemerkt', () => {
  assert.equal(pruefeSendungsdatum('2025-12-03', HEUTE), null, 'genau ein Jahr');
  assert.match(pruefeSendungsdatum('2025-12-02', HEUTE), /mehr als ein Jahr zurück/);
  assert.match(pruefeSendungsdatum('2016-12-03', HEUTE), /mehr als ein Jahr zurück/);
});

test('über einen 29. Februar hinweg zählt der Kalender, nicht 365 Tage', () => {
  assert.equal(pruefeSendungsdatum('2028-03-01', '2029-03-01'), null);
  assert.equal(pruefeSendungsdatum('2028-02-29', '2029-02-28'), null);
});

test('Ungültiges oder Leeres bleibt stumm, das prüft das Formular', () => {
  for (const datum of ['', null, undefined, '2026-02-30', '03.12.2026']) {
    assert.equal(pruefeSendungsdatum(datum, HEUTE), null, String(datum));
  }
});
