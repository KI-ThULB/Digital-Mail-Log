"""Chaos-Prüfungen: Server und Web-App unter Störungen.

Zwei Prüfstrecken, beide mit festem Seed und damit wiederholbar:

* ``ServerChaos`` startet den Server als eigenen Prozess und lässt den
  Chaos-Lauf aus ``werkzeuge/chaos.py`` kurz gegen ihn laufen – mit
  böswilligen Eingaben, gesperrter Datenbank, ausgefallener Fotoablage und
  einem harten Absturz. Der ausführliche Lauf ist das Werkzeug selbst; hier
  steht die kurze Fassung, damit jede Änderung sie besteht.
* ``WebAppChaos`` lässt die Warteschlange der Web-App im echten Browser gegen
  eine gestörte Verbindung laufen: Netz weg, Bestätigung verloren, Server
  belegt, Fehlerseite statt JSON, abgelaufene Anmeldung. Danach muss jede
  Erfassung genau einmal auf dem Server stehen, jede Berichtigung genau einmal
  gebucht sein, und kein Vorgang darf als Konflikt mit sich selbst hängen.

Alle Daten sind erfunden.
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

try:  # pragma: no cover - Umgebungsabhängig
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

from postbuch.api import Application
from postbuch.server import StaticFiles
from postbuch.storage import Store

WURZEL = Path(__file__).resolve().parent.parent
WEB = WURZEL / "web"


def _chaos_modul():
    spec = importlib.util.spec_from_file_location("chaos", WURZEL / "werkzeuge" / "chaos.py")
    modul = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modul  # Datenklassen suchen ihr Modul dort
    spec.loader.exec_module(modul)
    return modul


class ServerChaos(unittest.TestCase):
    def test_kurzer_chaos_lauf_ohne_befund(self):
        chaos = _chaos_modul()
        lauf = chaos.Lauf(seed=7, dauer=16, geraete=4, server_art="intern", absturz=True)
        befunde = lauf.ausfuehren()
        self.assertFalse(befunde, "\n" + befunde.bericht())
        # Der Lauf soll tatsächlich gearbeitet haben, nicht nur ohne Befund geblieben sein.
        self.assertGreater(len(lauf.bestaetigt.stand), 50)
        self.assertGreater(lauf.statistik[422], 0)
        # Die Sperre muss gegriffen haben. Einzelne Schreibanfragen melden das
        # mit 503, gesammelte Übertragungen mit „retry“ je Vorgang. Welche der
        # beiden in die Sperrzeit fällt, hängt vom Zeitablauf ab. Nur 503 zu
        # verlangen, ließ den Test in etwa jedem sechsten Lauf scheitern.
        self.assertGreater(lauf.statistik[503] + lauf.zurueckgestellt, 0)


class _Threaded(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class _Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


PNG = list(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")


@unittest.skipIf(sync_playwright is None, "Playwright ist nicht installiert.")
class WebAppChaos(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.store = Store(
            str(Path(cls.tmp.name) / "postbuch.sqlite3"), photo_dir=str(Path(cls.tmp.name) / "fotos")
        )
        app = StaticFiles(Application(cls.store, development_user="chaos", default_role="verwalten"), WEB)
        cls.server = make_server(
            "127.0.0.1", 0, app, server_class=_Threaded, handler_class=_Quiet
        )
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.port}/"
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.server.shutdown()
        cls.store.close()
        cls.tmp.cleanup()

    def setUp(self):
        self.context = self.browser.new_context(locale="de-DE")
        # Das Chromium der Tests stürzt bei der Prüfung der Spracherkennung auf
        # dem Gerät ab, siehe ``absturzWaechter`` in web/js/sprache.js.
        self.context.add_init_script(
            "window.SpeechRecognition = undefined; window.webkitSpeechRecognition = undefined;"
        )
        self.page = self.context.new_page()
        self.fehler = []
        self.page.on("pageerror", lambda exc: self.fehler.append(str(exc)))
        self.page.goto(self.base)
        self.page.wait_for_selector("#kennung:not(:empty)")
        # Erst wenn die App ihre eigene Übertragung am Ende des Starts erledigt
        # hat, steht die Anzeige der Warteschlange. Vorher füllte der Test die
        # Warteschlange gelegentlich, bevor die App sie ungestört leerte: Die
        # Störung griff dann ins Leere. Seit der Service Worker beim Start die
        # Texterkennung mitholt, war das Zeitfenster dafür größer geworden.
        self.page.wait_for_selector("#warteschlange:not(:empty)")
        self.sync_anfragen = 0
        # Jede Störung kommt vor, jede mehr als einmal, die verlorene Bestätigung
        # am häufigsten. Fest vorgegeben statt zufällig, damit jeder Lauf
        # dieselben Fälle trifft. Danach ist die Leitung wieder gesund.
        self.plan = [
            "netz_weg", "bestaetigung_verloren", "belegt", "fehlerseite", "anmeldung_abgelaufen",
            "bestaetigung_verloren", "netz_weg", "fehlerseite", "belegt",
            "anmeldung_abgelaufen", "bestaetigung_verloren",
        ]

    def tearDown(self):
        self.context.close()

    def _stoerer(self, route):
        """Eine gestörte Leitung zwischen Gerät und Server."""
        self.sync_anfragen += 1
        stoerung = self.plan.pop(0) if self.plan else "gesund"
        if stoerung == "netz_weg":
            route.abort("failed")  # Netz weg, bevor der Server etwas sieht
        elif stoerung == "bestaetigung_verloren":
            route.fetch()  # Server bucht …
            route.abort("failed")  # … aber die Bestätigung geht verloren
        elif stoerung == "belegt":
            route.fulfill(
                status=503,
                content_type="application/json",
                body='{"error": "Die Datenbank ist vorübergehend belegt.", "code": "retry"}',
                headers={"Retry-After": "1"},
            )
        elif stoerung == "fehlerseite":
            route.fulfill(status=200, content_type="text/html", body="<html>Wartung</html>")
        elif stoerung == "anmeldung_abgelaufen":
            route.fulfill(status=302, headers={"Location": "https://anmeldung.example/login"})
        else:
            route.continue_()

    def _durchlaufen(self, runden=40):
        """Löst die Übertragung immer wieder aus, dreifach gleichzeitig wie im Alltag
        (Start, Rückkehr in den Vordergrund, Speichern)."""
        return self.page.evaluate(
            """async (runden) => {
                const { store } = await import('./js/db.js');
                const { flushQueue } = await import('./js/api.js');
                let runde = 0, konflikte = 0, abgewiesen = 0;
                const meldungen = new Set();
                for (; runde < runden && (await store.queue()).length; runde++) {
                  const ergebnisse = await Promise.all([flushQueue(), flushQueue(), flushQueue()]);
                  for (const e of ergebnisse) {
                    konflikte += e.conflicts.length;
                    abgewiesen += e.rejected.length;
                    if (e.error) meldungen.add(e.error);
                  }
                }
                return { runden: runde, rest: (await store.queue()).length, konflikte, abgewiesen,
                         meldungen: [...meldungen] };
            }""",
            runden,
        )

    def test_warteschlange_kommt_unter_stoerungen_genau_einmal_an(self):
        page = self.page
        kennungen = page.evaluate(
            """async (n) => {
                const { store } = await import('./js/db.js');
                const { uuid } = await import('./js/api.js');
                const ids = [];
                for (let i = 0; i < n; i++) {
                  const id = uuid();
                  ids.push(id);
                  const data = {
                    direction: i % 2 ? 'incoming' : 'outgoing',
                    sender: { name: `Erika Musterfrau ${i}`, organisation: '', address: '' },
                    recipient: { name: '', organisation: 'Beispielverlag GmbH', address: '' },
                    description: `Chaos ${i}`, shipment_type: 'Brief', shipment_date: '2026-12-03',
                  };
                  await store.putEntry({ ...data, id, number: null, version: 1, photos: [], pending: 1 });
                  await store.enqueue({ op: 'create', id, data: { ...data, local_date: '2026-12-03' } });
                }
                return ids;
            }""",
            12,
        )

        page.route("**/api/v1/sync", self._stoerer)
        erste = self._durchlaufen()
        self.assertEqual(erste["rest"], 0, erste)
        self.assertEqual(erste["konflikte"], 0, erste)
        self.assertEqual(erste["abgewiesen"], 0, erste)
        # Eine Übertragung je Runde, auch wenn dreimal ausgelöst wurde.
        self.assertLessEqual(self.sync_anfragen, erste["runden"])
        # Die Meldungen unterscheiden „ohne Netz“ von einer Antwort des Servers.
        self.assertTrue(any("Anmeldung" in m for m in erste["meldungen"]), erste)
        self.assertTrue(any("Unerwartete Antwort" in m for m in erste["meldungen"]), erste)

        gespeichert = {e.id: e for e in self.store.entries(limit=1000) if e.id in kennungen}
        self.assertEqual(sorted(gespeichert), sorted(kennungen))
        self.assertTrue(all(e.current.version == 1 for e in gespeichert.values()))

        # Zweiter Durchgang: Berichtigungen und Stornierungen, deren Bestätigung
        # unterwegs verloren gehen kann. Jede muss genau einmal gebucht sein.
        page.evaluate(
            """async (ids) => {
                const { store } = await import('./js/db.js');
                for (const [i, id] of ids.entries()) {
                  const eintrag = await store.getEntry(id);
                  if (i < 6) {
                    const data = {
                      direction: eintrag.direction, sender: eintrag.sender, recipient: eintrag.recipient,
                      description: `${eintrag.description} berichtigt`, shipment_type: eintrag.shipment_type,
                      shipment_date: eintrag.shipment_date, postage_cents: eintrag.postage_cents,
                      psp_element: eintrag.psp_element, status: 'active', note: '',
                    };
                    await store.enqueue({ op: 'update', id, expected_version: 1, reason: 'Tippfehler', data });
                  } else if (i < 9) {
                    await store.enqueue({ op: 'cancel', id, expected_version: 1, reason: 'Doppelt erfasst' });
                  }
                }
            }""",
            kennungen,
        )
        self.plan = ["bestaetigung_verloren", "netz_weg", "bestaetigung_verloren", "belegt",
                     "bestaetigung_verloren"]
        zweite = self._durchlaufen()
        self.assertEqual(zweite["rest"], 0, zweite)
        self.assertEqual(zweite["konflikte"], 0, zweite)
        self.assertEqual(zweite["abgewiesen"], 0, zweite)
        for index, kennung in enumerate(kennungen):
            eintrag = self.store.get_entry(kennung)
            if index < 6:
                self.assertEqual(eintrag.current.version, 2, kennung)
                self.assertTrue(eintrag.current.fields.description.endswith("berichtigt"))
            elif index < 9:
                self.assertEqual(eintrag.current.version, 2, kennung)
                self.assertEqual(eintrag.current.fields.status, "cancelled")
            else:
                self.assertEqual(eintrag.current.version, 1, kennung)
        self.assertEqual(self.fehler, [])

    def test_abgewiesenes_foto_haelt_die_uebrigen_nicht_auf(self):
        from postbuch.domain import Fields

        eintrag = self.store.create_entry(
            Fields("incoming", sender="Otto Normal"), "chaos",
            local_date=__import__("datetime").date(2026, 12, 3),
        )
        ergebnis = self.page.evaluate(
            """async ({ entryId, png }) => {
                const { store } = await import('./js/db.js');
                const { flushQueue } = await import('./js/api.js');
                await store.putEntry({ id: entryId, version: 1, pending: 0, photos: [] });
                const bild = (zusatz) =>
                  new Blob([new Uint8Array(png), zusatz], { type: 'image/png' });
                // Sortiert vor den gültigen Fotos: ein Format, das der Server nicht annimmt.
                await store.putPhoto({ id: '00000000-a', entry_id: entryId, uploaded: 0,
                                       blob: new Blob(['kein Bild'], { type: 'image/heic' }),
                                       filename: 'beleg.heic', caption: '' });
                await store.putPhoto({ id: '11111111-b', entry_id: entryId, uploaded: 0,
                                       blob: bild('eins'), filename: 'eins.png', caption: '' });
                await store.putPhoto({ id: '22222222-c', entry_id: entryId, uploaded: 0,
                                       blob: bild('zwei'), filename: 'zwei.png', caption: '' });
                // Zweimal: die Warteschlange ist leer, die Fotos müssen trotzdem hinaus.
                await flushQueue();
                await flushQueue();
                const fotos = await store.photosFor(entryId);
                return Object.fromEntries(fotos.map((f) => [f.id, { hochgeladen: f.uploaded, fehler: f.error || '' }]));
            }""",
            {"entryId": eintrag.id, "png": PNG},
        )
        self.assertEqual(ergebnis["11111111-b"]["hochgeladen"], 1, ergebnis)
        self.assertEqual(ergebnis["22222222-c"]["hochgeladen"], 1, ergebnis)
        self.assertFalse(ergebnis["00000000-a"]["hochgeladen"], ergebnis)
        self.assertIn("image/heic", ergebnis["00000000-a"]["fehler"])
        self.assertEqual(len(self.store.get_entry(eintrag.id).active_photos), 2)
        self.assertEqual(self.fehler, [])


if __name__ == "__main__":
    unittest.main()
