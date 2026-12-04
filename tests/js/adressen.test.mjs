/**
 * Tests des Adressparsers.
 *
 * Ausführen: node --test tests/js/
 *
 * Die Beispiele sind erfunden und bilden typische Formen deutscher
 * Geschäftspost nach. Echte Sendungen gehören nicht in dieses Repository.
 */

import test from 'node:test';
import assert from 'node:assert/strict';

import {
  parseAddress,
  matchPostalLine,
  matchStreetLine,
  looksLikePerson,
  looksLikeOrganisation,
  normalise,
  parseLabel,
  istLesbar,
  ohneAnkerbeschriftung,
  glaetteZiffern,
  parseVermischt,
  parseSeite,
  zerlegeEinzeiler,
  strasseWirktVerlesen,
  anschriftHinweise,
} from '../../web/js/adressen.js';

test('Postleitzahlzeile in verschiedenen Schreibweisen', () => {
  assert.deepEqual(matchPostalLine('07743 Jena'), { postalCode: '07743', city: 'Jena', country: '' });
  assert.deepEqual(matchPostalLine('D-07743 Jena'), { postalCode: '07743', city: 'Jena', country: '' });
  assert.deepEqual(matchPostalLine('CH-8001 Zürich'), {
    postalCode: '8001',
    city: 'Zürich',
    country: 'Schweiz',
  });
  assert.equal(matchPostalLine('Bibliotheksplatz 2'), null);
  assert.equal(matchPostalLine('Rechnung 12345'), null);
});

test('Straßen- und Postfachzeile', () => {
  assert.equal(matchStreetLine('Bibliotheksplatz 2').street, 'Bibliotheksplatz 2');
  assert.equal(matchStreetLine('Am Steiger 3 c').street, 'Am Steiger 3 c');
  assert.equal(matchStreetLine('Tiergartenstr. 15-17').street, 'Tiergartenstr. 15-17');
  assert.equal(matchStreetLine('Postfach 10 01 41').street, 'Postfach 10 01 41');
  assert.equal(matchStreetLine('Postfach 10 01 41').isPostBox, true);
  assert.equal(matchStreetLine('07743 Jena'), null);
});

test('Person und Organisation unterscheiden', () => {
  assert.equal(looksLikePerson('Herrn Dr. André Karliczek'), true);
  assert.equal(looksLikePerson('Frau Prof. Dr. Maria Schmitt'), true);
  assert.equal(looksLikePerson('Springer Nature GmbH'), false);
  assert.equal(looksLikeOrganisation('Thüringer Universitäts- und Landesbibliothek'), true);
  assert.equal(looksLikeOrganisation('Springer Nature GmbH'), true);
  assert.equal(looksLikeOrganisation('Anna Beispiel'), false);
});

test('Vollständige Geschäftsanschrift', () => {
  const parsed = parseAddress(
    [
      'Friedrich-Schiller-Universität Jena',
      'Thüringer Universitäts- und Landesbibliothek',
      'Herrn Dr. André Karliczek',
      'Bibliotheksplatz 2',
      '07743 Jena',
    ].join('\n'),
  );
  assert.equal(parsed.postalCode, '07743');
  assert.equal(parsed.city, 'Jena');
  assert.equal(parsed.street, 'Bibliotheksplatz 2');
  assert.match(parsed.organisation, /Friedrich-Schiller-Universität Jena/);
  assert.equal(parsed.person, 'Dr. André Karliczek');
  assert.equal(parsed.confidence, 1);
});

test('Fensterumschlag mit Absenderzeile über der Anschrift', () => {
  const parsed = parseAddress(
    [
      'Springer Nature GmbH · Tiergartenstr. 17 · 69121 Heidelberg',
      'Thüringer Universitäts- und Landesbibliothek',
      'Erwerbung',
      'Bibliotheksplatz 2',
      '07743 Jena',
    ].join('\n'),
  );
  assert.equal(parsed.city, 'Jena');
  assert.match(parsed.returnLine, /Springer Nature/);
  assert.ok(!parsed.address.includes('Heidelberg'), 'Absenderzeile gehört nicht in die Anschrift');
});

test('Frankierzeilen und Sendungsnummern werden übergangen', () => {
  const parsed = parseAddress(
    [
      'DEUTSCHE POST',
      'Entgelt bezahlt',
      'EINSCHREIBEN',
      'Musterverlag GmbH',
      'Postfach 10 01 41',
      '10561 Berlin',
      'RR123456789DE',
    ].join('\n'),
  );
  assert.equal(parsed.postalCode, '10561');
  assert.equal(parsed.street, 'Postfach 10 01 41');
  assert.equal(parsed.shipmentType, 'Einschreiben');
  assert.ok(!parsed.address.includes('DEUTSCHE POST'));
  assert.ok(!parsed.address.includes('RR123456789DE'));
});

test('Auslandsanschrift mit Länderzeile', () => {
  const parsed = parseAddress(
    ['Bibliothek der ETH Zürich', 'Rämistrasse 101', 'CH-8092 Zürich', 'Schweiz'].join('\n'),
  );
  assert.equal(parsed.postalCode, '8092');
  assert.equal(parsed.country, 'Schweiz');
  assert.ok(parsed.address.includes('Schweiz'));
});

test('Unvollständige Erkennung erfindet nichts', () => {
  const parsed = parseAddress('unleserlich\n?????');
  assert.equal(parsed.postalCode, '');
  assert.equal(parsed.street, '');
  assert.ok(parsed.confidence < 0.5);
  assert.ok(parsed.notes.length >= 2);
});

test('Leerer Text ergibt leere Felder ohne Fehler', () => {
  const parsed = parseAddress('');
  assert.equal(parsed.confidence, 0);
  assert.equal(parsed.address, '');
  assert.deepEqual(parsed.lines, []);
});

test('Vergleichsform löst Umlaute und Ligaturen auf', () => {
  assert.equal(normalise('Universität Jena'), 'universitat jena');
  assert.equal(normalise('Straße'), 'strasse');
  assert.equal(normalise('FSU  Jena!'), 'fsu jena');
});

test('Paketetikett mit Empfänger ohne Person', () => {
  const parsed = parseAddress(
    ['DHL Paket', 'Universitätsklinikum Jena', 'Am Klinikum 1', '07747 Jena'].join('\n'),
  );
  assert.equal(parsed.shipmentType, 'Paket');
  assert.equal(parsed.person, '');
  assert.match(parsed.organisation, /Universitätsklinikum Jena/);
  assert.equal(parsed.street, 'Am Klinikum 1');
});

// ---------------------------------------------------------------------------
// Paketetiketten
//
// Ein Paketetikett ist kein Fensterumschlag: es benennt die Beteiligten
// ausdrücklich, und es steht viel darauf, was keine Anschrift ist. Die Vorlagen
// unten sind erfunden und bilden nach, was die Texterkennung an einem echten
// Etikett geliefert hat – Strichcodes als Buchstabensalat, Feldbeschriftungen,
// Haftungssätze.
// ---------------------------------------------------------------------------

const ETIKETT_MIT_ANKERN = [
  'DPD Deutschland GmbH',
  'ORT B4 0222',
  'lIl|Ilj 0H8Y',
  'Empfänger:',
  'Musterverlag GmbH',
  'Frau Anna Beispiel',
  'Tiergartenstr. 17',
  '69121 Heidelberg',
  'Absender:',
  'Thüringer Universitäts- und Landesbibliothek',
  'Bibliotheksplatz 2',
  '07743 Jena',
  'Referenz 1: 4711-0815',
  'Gewicht 22,00 kg',
  'Schäden müssen innerhalb von 7 Tagen gemeldet werden',
  '%(0Lj8 W1N',
];

test('Etikett: Beschriftungen trennen Empfänger und Absender', () => {
  const ergebnis = parseLabel(ETIKETT_MIT_ANKERN.join('\n'));
  assert.equal(ergebnis.ankerGefunden, true);
  assert.equal(ergebnis.empfaenger.postalCode, '69121');
  assert.equal(ergebnis.empfaenger.city, 'Heidelberg');
  assert.match(ergebnis.empfaenger.organisation, /Musterverlag GmbH/);
  assert.equal(ergebnis.empfaenger.person, 'Anna Beispiel');
  assert.equal(ergebnis.absender.postalCode, '07743');
  assert.match(ergebnis.absender.organisation, /Landesbibliothek/);
});

test('Etikett: Frachtführer, Feldbeschriftungen und Fließtext bleiben draußen', () => {
  const ergebnis = parseLabel(ETIKETT_MIT_ANKERN.join('\n'));
  const felder = [
    ergebnis.empfaenger.address,
    ergebnis.absender.address,
    ergebnis.empfaenger.organisation,
    ergebnis.absender.organisation,
  ].join(' | ');
  for (const fremd of ['DPD', 'Referenz', 'Gewicht', 'gemeldet', 'W1N', '0H8Y', 'ORT B4']) {
    assert.ok(!felder.includes(fremd), `„${fremd}“ gehört nicht in ein Adressfeld`);
  }
});

test('Etikett: Buchstabensalat aus Strichcodes fällt durch die Lesbarkeitsprüfung', () => {
  assert.equal(istLesbar('lIl|Ilj 0H8Y'), false);
  assert.equal(istLesbar('%(0Lj8 W1N'), false);
  assert.equal(istLesbar('J U 8 1 k'), false);
  assert.equal(istLesbar('0207'), false);
  assert.equal(istLesbar('Musterverlag GmbH'), true);
  assert.equal(istLesbar('07743 Jena'), true);
  assert.equal(istLesbar('Am Steiger 3'), true);
});

test('Etikett ohne Beschriftungen fällt auf die Umschlagsregel zurück', () => {
  const ergebnis = parseLabel(
    [
      'Springer Nature GmbH · Tiergartenstr. 17 · 69121 Heidelberg',
      'Thüringer Universitäts- und Landesbibliothek',
      'Bibliotheksplatz 2',
      '07743 Jena',
    ].join('\n'),
  );
  assert.equal(ergebnis.ankerGefunden, false);
  assert.equal(ergebnis.empfaenger.postalCode, '07743');
  assert.equal(ergebnis.absender.postalCode, '69121');
  assert.match(ergebnis.absender.organisation, /Springer Nature/);
});

test('Reines Rauschen füllt nichts', () => {
  const ergebnis = parseLabel(['lIl|Ilj 0H8Y', '%(0Lj8 W1N', 'J U 8 1 k', '0207'].join('\n'));
  assert.equal(ergebnis.empfaenger.address, '');
  assert.equal(ergebnis.absender.address, '');
  assert.equal(ergebnis.empfaenger.confidence, 0);
});

test('Ohne Postleitzahl und Straße wird keine Zeile zur Organisation befördert', () => {
  const parsed = parseAddress(['Sendung wurde sortiert', 'zugestellt am dienstag'].join('\n'));
  assert.equal(parsed.organisation, '');
  assert.equal(parsed.person, '');
  assert.equal(parsed.address, '');
});

test('Etikett: Beschriftung mit Angabe in derselben Zeile', () => {
  const ergebnis = parseLabel(
    [
      'Empfanger: Musterverlag GmbH',        // ohne Umlaut, wie oft erkannt
      'Tiergartenstr. 17',
      '69121 Heidelberg',
      'Absender Landesbibliothek Jena',
      'Bibliotheksplatz 2',
      '07743 Jena',
    ].join('\n'),
  );
  assert.equal(ergebnis.ankerGefunden, true);
  assert.match(ergebnis.empfaenger.organisation, /Musterverlag GmbH/);
  assert.equal(ergebnis.empfaenger.city, 'Heidelberg');
  assert.match(ergebnis.absender.organisation, /Landesbibliothek Jena/);
  assert.equal(ergebnis.absender.city, 'Jena');
});

test('Beschriftungen werden aus markierten Bereichen entfernt', () => {
  const text = ['Empfänger:', 'Musterverlag GmbH', 'Tiergartenstr. 17', '69121 Heidelberg'].join('\n');
  assert.equal(
    ohneAnkerbeschriftung(text),
    ['Musterverlag GmbH', 'Tiergartenstr. 17', '69121 Heidelberg'].join('\n'),
  );
  // Steht hinter der Beschriftung noch etwas, bleibt dieser Rest erhalten.
  assert.equal(ohneAnkerbeschriftung('Absender Landesbibliothek Jena'), 'Landesbibliothek Jena');
  assert.equal(ohneAnkerbeschriftung('Bibliotheksplatz 2'), 'Bibliotheksplatz 2');
});

test('Markierter Bereich: die Anschrift wird zerlegt, die Beschriftung nicht übernommen', () => {
  const parsed = parseAddress(
    ohneAnkerbeschriftung(
      ['Empfanger:', 'Musterverlag GmbH', 'Frau Anna Beispiel', 'Tiergartenstr. 17', '69121 Heidelberg'].join('\n'),
    ),
  );
  assert.equal(parsed.postalCode, '69121');
  assert.equal(parsed.person, 'Anna Beispiel');
  assert.match(parsed.organisation, /Musterverlag GmbH/);
  assert.ok(!parsed.address.includes('mpfanger'));
});

// ---------------------------------------------------------------------------
// Was ein echter Umschlag gelehrt hat
//
// Die Vorlage unten ist erfunden, bildet aber Zug um Zug nach, woran die
// Erkennung an einer echten Sendung scheiterte: Postleitzahl ohne Leerzeichen,
// Einrichtungen im Kompositum, eine Anrede allein auf einer Zeile und ein
// Satzzeichen, das die Erkennung an den Zeilenanfang setzte.
// ---------------------------------------------------------------------------

test('Postleitzahl auch ohne Leerzeichen vor dem Ort', () => {
  assert.deepEqual(matchPostalLine('04109Leipzig'), {
    postalCode: '04109',
    city: 'Leipzig',
    country: '',
  });
  assert.deepEqual(matchPostalLine('04109 Leipzig'), {
    postalCode: '04109',
    city: 'Leipzig',
    country: '',
  });
  // Eine Zahlenfolge ohne Ort bleibt keine Postleitzahlzeile.
  assert.equal(matchPostalLine('04109'), null);
  assert.equal(matchPostalLine('10011 41'), null);
});

test('Einrichtungen werden auch im Kompositum erkannt', () => {
  assert.equal(looksLikeOrganisation('Universitätsbibliothek Ilmenau'), true);
  assert.equal(looksLikeOrganisation('Landesverband Thüringen'), true);
  assert.equal(looksLikeOrganisation('Stadtverwaltung Jena'), true);
  assert.equal(looksLikeOrganisation('Anna Beispiel'), false);
  assert.equal(looksLikeOrganisation('André Karliczek'), false);
});

test('Geschäftspost mit Verband, c/o und Anrede auf eigener Zeile', () => {
  const parsed = parseAddress(
    [
      'Frau',
      'Maria Muster',
      'Deutscher Musterverband e.V.-',
      'Landesverband Sachsen c/o',
      'Stadtbibliothek Leipzig',
      '; Beispielplatz 2',
      '04109Leipzig',
    ].join('\n'),
  );
  assert.equal(parsed.postalCode, '04109');
  assert.equal(parsed.city, 'Leipzig');
  assert.equal(parsed.street, 'Beispielplatz 2', 'Satzzeichen vom Zeilenanfang fallen weg');
  assert.equal(parsed.person, 'Maria Muster');
  assert.match(parsed.organisation, /Stadtbibliothek Leipzig/);
  assert.match(parsed.organisation, /Musterverband/);

  // Das Anschriftenfeld behält die Reihenfolge des Umschlags.
  assert.equal(
    parsed.address,
    [
      'Maria Muster',
      'Deutscher Musterverband e.V.-',
      'Landesverband Sachsen c/o',
      'Stadtbibliothek Leipzig',
      'Beispielplatz 2',
      '04109 Leipzig',
    ].join('\n'),
  );
  // „Frau“ allein auf einer Zeile trägt nichts und gehört in kein Feld.
  assert.ok(!parsed.address.includes('Frau'));
});

test('Absender ohne Anschrift: nur der Name des Hauses', () => {
  // Auf vielen Geschäftsumschlägen steht als Absender nur die Einrichtung,
  // quer am Rand gedruckt. Der Papierrand hinterlässt dabei gern ein Zeichen.
  const parsed = parseAddress('Musterrat Sachsen e.V. _');
  assert.equal(parsed.organisation, 'Musterrat Sachsen e.V.');
  assert.equal(parsed.address, 'Musterrat Sachsen e.V.');
  assert.equal(parsed.person, '');
  assert.equal(parsed.postalCode, '');
});

test('Satzzeichen an den Zeilenrändern, Bedeutungstragendes bleibt', () => {
  const parsed = parseAddress(
    ['| Musterverband e.V.-', 'Landesstelle Sachsen', '; Beispielweg 3', '01067 Dresden ~'].join('\n'),
  );
  assert.match(parsed.organisation, /Musterverband e\.V\.-/, 'Der Trennstrich ist Teil des Namens');
  assert.equal(parsed.street, 'Beispielweg 3');
  assert.equal(parsed.city, 'Dresden');
  assert.ok(!parsed.address.includes('~'));
  assert.ok(!parsed.address.includes('|'));
});

test('Rücksendezeile eines Umschlags, mit Trennstrichen gelesen', () => {
  // So stand es an einem echten Umschlag, quer am oberen Rand gedruckt; die
  // Erkennung liest die Trenner als „|“. Die Angaben sind hier erfunden.
  const parsed = parseAddress('Musterrat Sachsen e.V. | Beispielstraße 4 | 01067 DRE .');
  assert.equal(parsed.organisation, 'Musterrat Sachsen e.V.');
  assert.equal(parsed.street, 'Beispielstraße 4');
  assert.equal(parsed.postalCode, '01067');
  assert.equal(parsed.city, 'DRE', 'der alleinstehende Punkt gehört zum Papierrand');
});

test('Buchstabensalat um eine gute Zeile herum wird verworfen', () => {
  const parsed = parseAddress(
    [
      'un EN',
      '7 Be An ZN A ) di | A M | 8',
      'A ME X a',
      'Musterrat Sachsen e.V. | Beispielstraße 4 | 01067 DRE .',
      'MG MAUS',
    ].join('\n'),
  );
  assert.equal(parsed.organisation, 'Musterrat Sachsen e.V.');
  assert.equal(parsed.street, 'Beispielstraße 4');
  assert.equal(parsed.address, 'Musterrat Sachsen e.V.\nBeispielstraße 4\n01067 DRE');
});

// Anlass: an einem Umschlag an eine Privatanschrift fehlten Postleitzahl und
// Ort ganz. Die Zeile war gelesen, aber als „O7749 Jena“ (Buchstabe O statt
// Null) oder auf zwei Zeilen verteilt – und verschwand dann stillschweigend.
// Die Angaben hier sind erfunden.

test('Buchstabe O statt führender Null in der Postleitzahl', () => {
  assert.equal(glaetteZiffern('O7749 Jena'), '07749 Jena');
  assert.equal(glaetteZiffern('Olbersdorf'), 'Olbersdorf', 'Ortsnamen bleiben unberührt');
  const parsed = parseAddress('Erika Musterfrau\nBeispielstraße 39\nO7749 Jena');
  assert.equal(parsed.postalCode, '07749');
  assert.equal(parsed.city, 'Jena');
  assert.equal(parsed.street, 'Beispielstraße 39');
});

test('Postleitzahl und Ort auf zwei Zeilen gelesen', () => {
  for (const text of [
    'Erika Musterfrau\nBeispielstraße 39\n07749\nJena',
    'Erika Musterfrau\nBeispielstraße 39\nO7749\nJena',
  ]) {
    const parsed = parseAddress(text);
    assert.equal(parsed.postalCode, '07749', text);
    assert.equal(parsed.city, 'Jena', text);
    assert.ok(parsed.address.endsWith('07749 Jena'), parsed.address);
  }
});

test('Unlesbare Ortszeile unter der Straße bleibt sichtbar', () => {
  const parsed = parseAddress('Erika Musterfrau\nBeispielstraße 39\n0?7#49 Jena');
  assert.equal(parsed.postalCode, '');
  assert.ok(parsed.address.includes('0?7#49 Jena'), 'die Zeile darf nicht verschwinden');
  assert.ok(parsed.notes.some((n) => n.includes('unter der Straße')));
});

// Anlass: die Texterkennung der Fotos-App las ein DPD-Etikett spaltenweise.
// Postleitzahl und Ort des Empfängers standen ganz am Ende, hinter dem
// kopfstehenden Absenderblock und der Anschrift des Depots. Aufbau wie am
// echten Etikett, Angaben erfunden.
const DURCHEINANDER = [
  'Erika Musterfrau',
  'dpd',
  'Tel. 030 1234567',
  'Beispielstr 39',
  'DE-10115 Berlin',
  'Musterweg 100',
  'Musterdruck',
  'Absender',
  'DE-12345 Depotstadt',
  'Lagerstr.',
  'DPD Deutschland GmbH',
  'Depot 0010999',
  'DE-07749 Jena',
].join('\n');

test('Spaltenweise gelesenes Paketetikett wird nach Bausteinen sortiert', () => {
  const r = parseVermischt(DURCHEINANDER);
  assert.equal(r.empfaenger.person, 'Erika Musterfrau');
  assert.equal(r.empfaenger.address, 'Erika Musterfrau\nBeispielstr 39\n07749 Jena');
  assert.equal(r.empfaenger.postalCode, '07749');
  assert.equal(r.absender.organisation, 'Musterdruck');
  assert.equal(r.absender.address, 'Musterdruck\nMusterweg 100\n10115 Berlin');
  assert.ok(r.notes.some((n) => n.includes('Frachtführer')));
  assert.ok(!r.empfaenger.address.includes('Depotstadt'));
  assert.ok(!r.absender.address.includes('Depotstadt'));
});

test('Absenderblock hinter der Beschriftung in normaler Reihenfolge', () => {
  const r = parseVermischt(
    'Absender:\nMusterverlag GmbH\nBeispielweg 3\n10115 Berlin\nMax Muster\nAm Markt 1\n99423 Weimar',
  );
  assert.equal(r.absender.address, 'Musterverlag GmbH\nBeispielweg 3\n10115 Berlin');
  assert.equal(r.empfaenger.address, 'Max Muster\nAm Markt 1\n99423 Weimar');
});

test('Ein einzelner Adressblock bleibt dem gewöhnlichen Parser', () => {
  assert.equal(parseVermischt('Erika Musterfrau\nBeispielstraße 39\n07749 Jena'), null);
});

// Anlass: bei einem Brief war der Absenderbereich sauber markiert, darin stand
// nur die einzeilige Absenderangabe. Der Parser legte sie als Rücksendezeile
// beiseite, und für die Anschrift blieb nichts. Angaben erfunden.
test('Einzeilige Absenderangabe im markierten Bereich wird zur Anschrift', () => {
  for (const zeile of [
    'Musterverein e.V. · Beispielweg 3 · 99423 Weimar',
    'Musterverein e.V. - Beispielweg 3 - 99423 Weimar',
    'Musterverein e.V., Beispielweg 3, 99423 Weimar',
    'Abs.: Musterverein e.V., Beispielweg 3, 99423 Weimar',
    'Musterverein e.V. | Beispielweg 3 | 99423 Weimar',
  ]) {
    const p = parseSeite(zeile);
    assert.equal(p.address, 'Musterverein e.V.\nBeispielweg 3\n99423 Weimar', zeile);
    assert.equal(p.organisation, 'Musterverein e.V.', zeile);
  }
  // Rauschen um die Zeile herum stört nicht.
  const p = parseSeite('x Ae\nMusterverein e.V. · Beispielweg 3 · 99423 Weimar\nMG');
  assert.equal(p.postalCode, '99423');
});

test('Einzeiler nur mit Leerzeichen getrennt', () => {
  assert.deepEqual(zerlegeEinzeiler('Max Muster Am Steinbruch 12 07743 Jena'), [
    'Max Muster',
    'Am Steinbruch 12',
    '07743 Jena',
  ]);
  assert.deepEqual(zerlegeEinzeiler('Musterrat Erika Muster Straße 4 99423 Weimar'), [
    'Musterrat',
    'Erika Muster Straße 4',
    '99423 Weimar',
  ]);
  assert.equal(zerlegeEinzeiler('Musterverein e.V.'), null);
});

test('Eine mehrzeilige Anschrift bleibt, wie sie ist', () => {
  const p = parseSeite('Erika Musterfrau\nBeispielstraße 39\n07749 Jena');
  assert.equal(p.address, 'Erika Musterfrau\nBeispielstraße 39\n07749 Jena');
  assert.ok(!p.notes.some((n) => n.includes('in einer Zeile')));
});

// Anlass: am gedruckten Brief kommt der Mittelpunkt der Absenderzeile selten
// als Mittelpunkt an. Gemessen an erzeugten Streifen in Briefgröße las die
// Erkennung ihn als „-“, „:“, „+“, „_“, ans nächste Wort geklebt oder gar
// nicht, auch gemischt in derselben Zeile. Die Lesungen unten sind in dieser
// Form aufgetreten, die Angaben sind erfunden.
test('Verlesene Trennzeichen der Absenderzeile trennen trotzdem', () => {
  for (const zeile of [
    'Musterverein e.V. : Beispielweg 3 - 99423 Weimar',
    'Musterverein e.V. : Beispielweg 3 : 99423 Weimar',
    'Musterverein e.V. -Beispielweg 3 - 99423 Weimar',
    'Musterverein e.V. - Beispielweg 3 99423 Weimar',
    'Musterverein e.V. - Beispielweg 3 + 99423 Weimar',
    'Musterverein e.V. _ Beispielweg 3 _ 99423 Weimar',
    'Musterverein e.V.- Beispielweg 3. · 99423 Weimar',
    'Musterverein e.V. Beispielweg 3 99423 Weimar',
    "Musterverein e.V. | Beispielweg 3 ' 99423 Weimar",
  ]) {
    const p = parseSeite(zeile);
    assert.equal(p.address, 'Musterverein e.V.\nBeispielweg 3\n99423 Weimar', zeile);
    assert.equal(p.organisation, 'Musterverein e.V.', zeile);
    assert.equal(p.street, 'Beispielweg 3', zeile);
  }
});

test('Einzeiler: Hausnummernbereich, Postfach, verlesene Postleitzahl, Bindestrichname', () => {
  assert.deepEqual(zerlegeEinzeiler('Musterverein e.V. - Beispielweg 12 - 14 - D-99423 Weimar'), [
    'Musterverein e.V.',
    'Beispielweg 12-14',
    'D-99423 Weimar',
  ]);
  assert.deepEqual(zerlegeEinzeiler('Musterverein e.V. Postfach 10 01 41 07701 Jena'), [
    'Musterverein e.V.',
    'Postfach 10 01 41',
    '07701 Jena',
  ]);
  assert.equal(parseSeite('Musterverein e.V. · Beispielweg 3 · O7743 Jena').postalCode, '07743');
  // „Universitäts- und“ ist ein Wort mit Ergänzungsstrich, keine Trennstelle.
  assert.deepEqual(
    zerlegeEinzeiler('Beispiel Universitäts- und Landesbibliothek · Musterplatz 2 · 07743 Jena'),
    ['Beispiel Universitäts- und Landesbibliothek', 'Musterplatz 2', '07743 Jena'],
  );
  // Eine Rechtsform gehört nicht zum Straßennamen.
  assert.deepEqual(zerlegeEinzeiler('Abs: Musterverlag GmbH Lange Straße 4 99423 Weimar'), [
    'Musterverlag GmbH',
    'Lange Straße 4',
    '99423 Weimar',
  ]);
});

test('Gewöhnliche Zeilen sind keine Einzeiler', () => {
  for (const zeile of ['07743 Jena', 'D-07743 Jena', 'DE 07743 Jena', 'Bibliotheksplatz 2', 'Musterverein e.V.']) {
    assert.equal(zerlegeEinzeiler(zeile), null, zeile);
  }
});

// Anlass: eine schief fotografierte, unterstrichene Absenderzeile las die
// Erkennung doppelt, die zweite Lesung stammte aus der Unterstreichung.
test('Doppelt gelesene Absenderzeile ergibt eine Anschrift', () => {
  const p = parseSeite(
    'Musterverein e.V. - Beispielweg 3 - 99423 Weimar\nMuSSrverein 6 V.- Beispielweg 3 - 99423 Weimar',
  );
  assert.equal(p.address, 'Musterverein e.V.\nBeispielweg 3\n99423 Weimar');
  assert.ok(p.notes.some((n) => n.includes('mehrfach gelesen')));
});

test('Name oben, Straße und Ort in einer Zeile darunter', () => {
  const p = parseSeite('Musterverein e.V.\nBeispielweg 3, 99423 Weimar');
  assert.equal(p.address, 'Musterverein e.V.\nBeispielweg 3\n99423 Weimar');
});

// Großzügig markiert: die Rücksendezeile des Fensters liegt mit im Rechteck
// des Empfängers. Sie darf nicht in dessen Anschrift geraten.
test('Rücksendezeile im markierten Empfängerbereich bleibt außen vor', () => {
  const p = parseSeite(
    'Musterverein e.V. : Hauptweg 7 : 99423 Weimar\nErika Musterfrau\nBeispielstraße 39\n07749 Jena',
  );
  assert.equal(p.address, 'Erika Musterfrau\nBeispielstraße 39\n07749 Jena');
  assert.match(p.returnLine, /Musterverein/);
});

// Anlass: beim ganzen Umschlag galt als Rücksendezeile nur, was einen
// Mittelpunkt oder Gedankenstrich enthielt. War der Mittelpunkt verlesen,
// blieb der Absender im Block des Empfängers stehen.
test('Ganzer Umschlag: verlesene Rücksendezeile wird trotzdem zum Absender', () => {
  const ergebnis = parseLabel(
    [
      'Musterverlag GmbH : Hauptstr. 4 : 10115 Berlin',
      'Beispiel-Universitaet Jena',
      'Beispielbibliothek',
      'Musterplatz 2',
      '07743 Jena',
    ].join('\n'),
  );
  assert.equal(ergebnis.absender.address, 'Musterverlag GmbH\nHauptstr. 4\n10115 Berlin');
  assert.equal(ergebnis.empfaenger.postalCode, '07743');
  assert.ok(!ergebnis.empfaenger.address.includes('10115'));
});

test('Straße und Ort in einer Zeile machen den Empfänger nicht zum Absender', () => {
  const p = parseAddress('Erika Musterfrau\nBeispielweg 3, 07743 Jena');
  assert.equal(p.returnLine, '');
});

test('Etikett: einzeiliger Absender hinter der Beschriftung', () => {
  const ergebnis = parseLabel(
    'Empfänger:\nErika Musterfrau\nBeispielweg 3\n07743 Jena\nAbsender: Musterverein e.V. · Hauptweg 7 · 99423 Weimar',
  );
  assert.equal(ergebnis.absender.address, 'Musterverein e.V.\nHauptweg 7\n99423 Weimar');
  assert.equal(ergebnis.empfaenger.address, 'Erika Musterfrau\nBeispielweg 3\n07743 Jena');
});

// Anlass: „DE-07749“ mit durchgestrichener Null wurde als „807749“ gelesen.
// Die Zeile muss eine Postleitzahlzeile bleiben, sonst kann die Prüfung die
// richtige Zahl nicht anbieten. Angaben erfunden.
test('Sechs Ziffern vor dem Ort bleiben eine Postleitzahlzeile', () => {
  const p = parseAddress('Erika Musterfrau\nBeispielstraße 39\n899423 Weimar');
  assert.equal(p.postalCode, '899423');
  assert.equal(p.city, 'Weimar');
  assert.equal(p.street, 'Beispielstraße 39');
  // Eine bloße sechsstellige Zahl ist keine.
  assert.equal(matchPostalLine('683304'), null);
});

// Befund 31: Brief im Fensterumschlag, Anschrift in Schreibmaschinenschrift,
// darüber eine Bezugszeile und eine Personalnummer, ganz oben klein die
// Absenderangabe. Mit der Kamera aufgenommen und das ganze Fenster markiert.
// Die Rohtexte folgen im Aufbau den echten Lesungen, die Angaben sind erfunden.
test('Fenster markiert: verlesene Absenderzeile wird nicht zur Organisation', () => {
  const p = parseSeite(
    'VCF = RBTEIUNG BEISPIE LindEnstra S SET\n104711 .\n\n123456780001 .\n' +
      '| Erika Musterfrau )\nAhornbergstraße 14 ©\n\n/ 07749 Jena |',
  );
  assert.equal(p.organisation, '');
  assert.equal(p.person, 'Erika Musterfrau');
  assert.equal(p.street, 'Ahornbergstraße 14');
  assert.equal(p.address, 'Erika Musterfrau\nAhornbergstraße 14\n07749 Jena');
  assert.ok(p.notes.some((n) => n.includes('Absenderangabe')));
});

test('Fenster markiert: Störzeichen am Rand der Zeilen fallen weg', () => {
  const p = parseSeite(
    'TER ADteNUNG BEISPIELe = Lindenstralse 28;\n104711\n12345678-0001\n' +
      "Erika Musterfrau\n' b Ahornbergstraße 14\n5 07749 Jena",
  );
  assert.equal(p.organisation, '');
  assert.equal(p.person, 'Erika Musterfrau');
  assert.equal(p.street, 'Ahornbergstraße 14');
  assert.equal(p.postalCode, '07749');
  assert.equal(p.city, 'Jena');

  const q = parseSeite(
    'ETF = ABKENUAG BEISPIHE LindEnstralse ZT, *\n104711 ©\n\n/ 12345678—-0001 }\n' +
      '‘ Erika Musterfrau 3\n| Ahornbergstraße 14 5\n07749 Jena',
  );
  assert.equal(q.organisation, '');
  assert.equal(q.person, 'Erika Musterfrau');
  assert.equal(q.street, 'Ahornbergstraße 14');
});

test('Eine Organisation über dem Namen bleibt Organisation', () => {
  // Gegenprobe: die erste Zeile ist nur dann Absenderangabe, wenn sie nach
  // Straße oder Postleitzahl aussieht.
  const p = parseAddress('Musterverein e.V.\nErika Musterfrau\nAhornweg 14\n07749 Jena');
  assert.equal(p.organisation, 'Musterverein e.V.');
  assert.equal(p.person, 'Erika Musterfrau');
  const q = parseAddress('Wohnheim Am Steiger\nErika Musterfrau\nAhornweg 14\n07749 Jena');
  assert.equal(q.organisation, 'Wohnheim Am Steiger');
});

test('Verlesene Straße wird erkannt, echte Schreibweisen nicht', () => {
  for (const verlesen of ['rn aße 14', 'Ahornbergstr aße 14', 'b Ahornweg 3', 'ra 14']) {
    assert.equal(strasseWirktVerlesen(verlesen), true, verlesen);
  }
  for (const echt of [
    'Am Ring 3', 'An der Au 1', 'Im Tal 2', 'Auf dem Kamp 7', 'Straße des 17. Juni 12',
    'Rudolf-Breitscheid-Straße 4', 'Hinter der Kirche 2a', 'Postfach 10 01 41', 'Beispielweg 12-14',
    'St. Jakobsweg 5', 'Zur alten Mühle 3',
  ]) {
    assert.equal(strasseWirktVerlesen(echt), false, echt);
  }
});

// Gespeichert war beim echten Brief nur die verlesene Straße mit Postleitzahl
// und Ort, Name und Organisation fehlten. Übernommen wurde ohne jeden Hinweis.
test('Hinweise zu verlesener Straße und fehlendem Namen', () => {
  const p = parseAddress('rn aße 14\n07749 Jena');
  const nachErkennung = anschriftHinweise(p, { nachErkennung: true });
  assert.equal(nachErkennung.length, 2);
  assert.ok(nachErkennung[0].includes('„rn aße 14“'));
  assert.ok(nachErkennung[1].includes('Name'));
  // Beim Tippen zählt nur die Straße: ein Absender ohne Namen ist erlaubt.
  assert.equal(anschriftHinweise(p).length, 1);
  assert.deepEqual(
    anschriftHinweise(parseAddress('Erika Musterfrau\nAhornweg 14\n07749 Jena'), { nachErkennung: true }),
    [],
  );
  assert.deepEqual(anschriftHinweise(parseAddress(''), { nachErkennung: true }), []);
});
