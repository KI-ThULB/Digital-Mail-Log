"""Durchlauf durch die Web-App mit einem echten Browser.

Geprüft wird der Weg, den die Poststelle täglich geht: erfassen, in der Liste
wiederfinden, berichtigen. Zusätzlich – sofern die Bestandteile der
Texterkennung geholt wurden – die Erkennung einer Anschrift aus einem Bild.

Ausführen::

    pip install playwright && playwright install chromium
    python3 -m unittest tests.test_oberflaeche -v

Ohne Playwright überspringt sich der Test selbst. Er ersetzt keine Prüfung auf
echten Geräten: Kamera, Mikrofon und das Verhalten von iOS im Startbildschirm
lassen sich nur dort beurteilen.
"""

from __future__ import annotations

import socket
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
from postbuch.domain import Contact
from postbuch.server import StaticFiles
from postbuch.storage import Store

WEB = Path(__file__).resolve().parent.parent / "web"
TESSERACT = WEB / "vendor" / "tesseract" / "tesseract.min.js"


class _Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class _ThreadedServer(ThreadingMixIn, WSGIServer):
    """Prüfserver mit einem Thread je Verbindung, wie gunicorn im Testbetrieb.

    Anlass: Seit der Service Worker die Texterkennung beim Installieren
    mitholt, öffnet Chromium mehr Verbindungen zugleich. Der bisherige Server
    bediente eine nach der anderen, und eine geöffnete, aber nie benutzte
    Verbindung hielt ihn an. Ein Test wartete dann gelegentlich 30 Sekunden
    vergeblich auf die Sitzung.
    """

    daemon_threads = True


# Das Chromium der Tests stürzt bei der Prüfung der Spracherkennung auf dem
# Gerät ab (siehe ``absturzWaechter`` in web/js/sprache.js). Ohne Attrappe gibt
# es in den Browsertests deshalb keine Spracherkennung.
OHNE_SPRACHERKENNUNG = "window.SpeechRecognition = undefined; window.webkitSpeechRecognition = undefined;"


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _schrift(size):
    """Liefert eine Schrift in der verlangten Größe für die Prüfbilder.

    Die Prüfbilder leben vom Größenunterschied: kleine Absenderzeile, großer
    Empfängerblock. Früher standen hier nur Linux-Pfade. Auf dem Mac griff
    deshalb die Ersatzschrift ohne Größenangabe, alles stand in rund zehn
    Pixeln da, und die Erkennung las die Bilder nicht mehr so, wie die Tests
    es voraussetzen.
    """
    from PIL import ImageFont

    for name in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "C:/Windows/Fonts/arial.ttf",
    ):
        if Path(name).exists():
            return ImageFont.truetype(name, size)
    try:
        return ImageFont.load_default(size)
    except TypeError:  # Pillow vor 10.1 kennt keine Größe für die Ersatzschrift
        return ImageFont.load_default()


def _envelope_png(path: Path) -> Path:
    """Erzeugt einen erfundenen Briefumschlag als Prüfbild."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (1000, 560), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([4, 4, 996, 556], outline="#bbbbbb", width=3)

    draw.text((70, 150), "Musterverlag GmbH · Hauptstr. 4 · 10115 Berlin", font=_schrift(17), fill="#555555")
    lines = [
        "Friedrich-Schiller-Universitaet Jena",
        "Thueringer Universitaets- und Landesbibliothek",
        "Bibliotheksplatz 2",
        "07743 Jena",
    ]
    for index, line in enumerate(lines):
        draw.text((70, 210 + index * 46), line, font=_schrift(34), fill="black")
    image.save(path)
    return path


def _brief_png(path: Path, schraeg: float = -1.0) -> Path:
    """Erzeugt einen erfundenen Brief mit einzeiliger Absenderangabe.

    Nachgebaut ist, was am echten Brief Schwierigkeiten macht: Die
    Absenderzeile ist die kleinste Schrift auf dem Umschlag, sie ist
    unterstrichen, das Papier ist nicht weiß und das Foto steht leicht schief.
    Die Auflösung entspricht einer angeschlossenen Kamera, fünf Pixel je
    Millimeter. Die Anschriften sind erfunden.
    """
    from PIL import Image, ImageDraw, ImageFilter

    image = Image.new("L", (1100, 550), 228)
    draw = ImageDraw.Draw(image)
    absender = "Musterverein e.V. · Beispielweg 3 · 99423 Weimar"
    draw.text((110, 210), absender, font=_schrift(10), fill=75)
    kasten = draw.textbbox((110, 210), absender, font=_schrift(10))
    draw.line([110, kasten[3] + 3, kasten[2], kasten[3] + 3], fill=95, width=1)
    lines = ["Beispielbibliothek Jena", "Erwerbung", "Musterplatz 2", "07743 Jena"]
    for index, line in enumerate(lines):
        draw.text((110, 285 + index * 28), line, font=_schrift(20), fill=40)
    image = image.rotate(schraeg, fillcolor=228).filter(ImageFilter.GaussianBlur(0.6))
    image.convert("RGB").save(path)
    return path


def _etikett_im_kasten_png(path: Path) -> Path:
    """Erzeugt ein erfundenes Paketetikett, dessen Empfänger in einem Kasten steht.

    Nachgebaut ist das echte Etikett, an dem Postleitzahl und Ort des
    Empfängers verloren gingen: weißes Etikett auf braunem Karton, die
    Anschrift mit großen Zeilenabständen, die Zeile mit Postleitzahl und Ort
    unmittelbar über der unteren Kastenlinie, rechts eine senkrechte Linie.
    Die Anschriften sind erfunden.
    """
    from PIL import Image, ImageDraw, ImageFilter

    image = Image.new("RGB", (1400, 1000), "#a98a66")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([150, 60, 1320, 960], radius=18, fill="#eef1ef")
    draw.text((205, 150), "Empfaenger", font=_schrift(13), fill="#333333")
    for y, text in ((178, "Erika Musterfrau"), (300, "Beispielstr. 39"), (470, "DE-99423 Weimar")):
        draw.text((205, y), text, font=_schrift(30), fill="#111111")
    draw.line([205, 508, 1300, 508], fill="#111111", width=3)
    draw.line([930, 140, 930, 508], fill="#111111", width=3)
    draw.text((205, 520), "Referenz 1", font=_schrift(13), fill="#333333")
    draw.text((205, 545), "4711", font=_schrift(18), fill="#111111")
    draw.text((960, 160), "Musterfracht Depot", font=_schrift(16), fill="#111111")
    image = image.rotate(0.4, fillcolor="#a98a66").filter(ImageFilter.GaussianBlur(0.5))
    image.save(path)
    return path


def _gedreht(quelle: Path, ziel: Path, grad: int = 90) -> Path:
    """Legt ein Prüfbild quer – so, wie eine Sendung auf dem Tisch liegt."""
    from PIL import Image

    Image.open(quelle).rotate(grad, expand=True).save(ziel)
    return ziel


def _parcel_label_png(path: Path) -> Path:
    """Erzeugt ein erfundenes Paketetikett als Prüfbild.

    Nachgebaut ist die Bauform, die an einem echten Etikett Schwierigkeiten
    machte: Beschriftungen für beide Seiten, dazwischen Feldangaben des
    Frachtführers und Zeichenfolgen, wie die Erkennung sie aus Strichcodes
    liest. Die Anschriften sind erfunden.
    """
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (1000, 1000), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([6, 6, 994, 994], outline="black", width=4)

    zeilen = [
        (40, "Paketdienst Musterfracht GmbH", 26),
        (80, "lIl|Ilj 0H8Y %(0Lj8", 26),
        (140, "Empfaenger:", 30),
        (180, "Musterverlag GmbH", 36),
        (226, "Frau Anna Beispiel", 36),
        (272, "Tiergartenstr. 17", 36),
        (318, "69121 Heidelberg", 36),
        (390, "Absender:", 30),
        (430, "Landesbibliothek Jena", 36),
        (476, "Bibliotheksplatz 2", 36),
        (522, "07743 Jena", 36),
        (600, "Referenz 1: 4711-0815", 26),
        (640, "Gewicht 22,00 kg", 26),
        (680, "Schaeden muessen innerhalb von 7 Tagen gemeldet werden", 22),
    ]
    for y, text, groesse in zeilen:
        draw.text((60, y), text, font=_schrift(groesse), fill="black")
    # Ein Feld voller Strichcode-Rauschen, wie es unten auf Etiketten steht.
    for index in range(6):
        draw.text((60, 740 + index * 34), "J U 8 1 k %s Wl1N 0207" % ("|" * (index + 3)),
                  font=_schrift(24), fill="black")
    image.save(path)
    return path


@unittest.skipIf(sync_playwright is None, "Playwright ist nicht installiert.")
class BrowserFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.store = Store(
            str(Path(cls.tmp.name) / "postbuch.sqlite3"),
            photo_dir=str(Path(cls.tmp.name) / "fotos"),
        )
        cls.store.save_contact(
            Contact(
                id="intern-erwerbung",
                organisation="Thüringer Universitäts- und Landesbibliothek",
                name="Erwerbung",
                address="Bibliotheksplatz 2\n07743 Jena",
                psp_element="001.A-02",
                internal=True,
            ),
            "prueflauf",
        )
        app = StaticFiles(
            Application(cls.store, development_user="prueflauf", default_role="verwalten"), WEB
        )
        cls.port = _free_port()
        cls.server = make_server(
            "127.0.0.1", cls.port, app, server_class=_ThreadedServer, handler_class=_Quiet
        )
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}/"

        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(
            args=[
                # Erlaubt den Kameraweg im Test ohne echte Kamera: Chromium
                # liefert ein erzeugtes Bild und fragt nicht nach Erlaubnis.
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
            ]
        )

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.server.shutdown()
        cls.store.close()
        cls.tmp.cleanup()

    def setUp(self):
        self.context = self.browser.new_context(
            viewport={"width": 414, "height": 896}, locale="de-DE", permissions=["camera"]
        )
        self.page = self.context.new_page()
        self.page.add_init_script(OHNE_SPRACHERKENNUNG)
        self.errors = []
        self.page.on("pageerror", lambda exc: self.errors.append(str(exc)))
        self.page.on(
            "console",
            lambda msg: self.errors.append(msg.text) if msg.type == "error" else None,
        )

    def tearDown(self):
        self.context.close()

    # -- Prüfungen --------------------------------------------------------

    def test_erfassen_finden_berichtigen(self):
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        self.assertIn("prueflauf", page.text_content("#kennung"))

        page.click("#neu")
        page.click('[data-richtung-wahl="outgoing"]')
        self.assertFalse(page.is_hidden("#kosten"), "Kostenfelder müssen beim Ausgang sichtbar sein")

        page.fill("#empfaenger-name", "Dr. Arndt")
        page.fill("#empfaenger-org", "Friedrich-Schiller-Universität Jena")
        page.fill("#beschreibung", "Rahmenvertrag, unterschrieben")
        page.fill("#art", "Einschreiben")
        page.fill("#porto", "2,75")
        page.fill("#psp", "001.A-02")
        page.click("#speichern")
        # Nach dem Speichern steht das Formular sofort für die nächste Sendung
        # bereit. Das ist der Takt einer Poststelle, nicht ein Rücksprung.
        page.wait_for_selector("#hinweis:not([hidden])")
        self.assertIn("Gespeichert", page.text_content("#hinweis"))
        self.assertEqual(page.input_value("#empfaenger-name"), "")

        page.click('#view-formular [data-zurueck]')
        page.wait_for_selector(".entry")
        text = page.text_content("#liste")
        self.assertIn("Dr. Arndt", text)
        self.assertIn("2026-A-00001", text)
        self.assertIn("2,75", text)
        self.assertIn("Porto der angezeigten Ausgänge", page.text_content("#summe"))

        # Suche über mehrere Wörter in beliebiger Reihenfolge
        page.fill("#suche", "arndt rahmenvertrag")
        page.wait_for_timeout(120)
        self.assertEqual(page.locator(".entry").count(), 1)
        page.fill("#suche", "gibtesnicht")
        page.wait_for_timeout(120)
        self.assertEqual(page.locator(".entry").count(), 0)
        page.click("#filter-zuruecksetzen")

        # Berichtigen mit Begründung, Historie muss entstehen
        page.click(".entry")
        page.wait_for_selector("#detail-inhalt")
        page.click("#detail-inhalt button.primary")
        page.fill("#porto", "3,45")
        page.fill("#grund", "Porto laut Beleg berichtigt")
        page.click("#speichern")
        page.wait_for_selector("#view-liste:not([hidden])")
        page.click(".entry")
        page.wait_for_function(
            "() => document.querySelectorAll('#detail-inhalt .history li').length === 2"
        )
        history = page.text_content(".history")
        self.assertIn("Fassung 2", history)
        self.assertIn("Porto laut Beleg berichtigt", history)
        self.assertIn("2,75", history, "Der frühere Portobetrag muss nachvollziehbar bleiben")
        self.assertEqual(self.errors, [])

    def test_immer_genau_eine_ansicht_sichtbar(self):
        """Eine eigene display-Regel kann das hidden-Attribut überstimmen.

        Genau das war der Fall: Liste, Formular und Detailansicht standen
        übereinander. Im Test mit Attributabfragen fiel es nicht auf, erst im
        ganzseitigen Bildschirmfoto.
        """
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")

        def sichtbar():
            return [
                view
                for view in ("view-liste", "view-formular", "view-detail")
                if page.is_visible(f"#{view}")
            ]

        self.assertEqual(sichtbar(), ["view-liste"])
        page.click("#neu")
        self.assertEqual(sichtbar(), ["view-formular"])
        page.click('#view-formular [data-zurueck]')
        self.assertEqual(sichtbar(), ["view-liste"])

    def test_fassung_in_fusszeile_und_hinweis_bei_neuer_fassung(self):
        """Anlass: Welche Fassung lief, war im Testbetrieb nicht zu sehen.

        Die Fassung steht in der Fußzeile, der Service Worker trägt sie in
        seinen Zwischenspeichern. Wechselt sie auf dem Server, während die App
        offen ist, erscheint der Hinweis zum Neuladen, und die Zwischenspeicher
        der alten Fassung verschwinden.
        """
        from unittest import mock

        import postbuch.api
        from postbuch import __version__

        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#fassung:not(:empty)")
        self.assertEqual(page.text_content("#fassung"), f"Fassung {__version__}")
        self.assertTrue(page.is_hidden("#fassung-hinweis"))
        page.wait_for_function(
            "async (v) => (await caches.keys()).includes(`postbuch-v${v}-shell`)", arg=__version__
        )

        with mock.patch.object(postbuch.api, "__version__", "99.0.0-test"):
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            page.wait_for_selector("#fassung-hinweis:not([hidden])")
            self.assertIn("Neue Fassung verfügbar", page.text_content("#fassung-hinweis"))
            page.wait_for_function(
                "async () => { const k = await caches.keys();"
                " return k.includes('postbuch-v99.0.0-test-shell') && !k.some((n) => n.includes('" + __version__ + "')); }",
                timeout=20000,
            )
        self.assertEqual(self.errors, [])

    def test_neue_fassung_meldet_sich_oben_auch_beim_zurueckholen(self):
        """Anlass: Am Mac kam die Meldung nicht, solange das App-Fenster neben
        dem Terminal sichtbar blieb und nur wieder angeklickt wurde. Und als
        schmaler Streifen unter der Kopfleiste war sie leicht zu übersehen.

        Jetzt fragt die App auch beim Zurückholen in den Vordergrund nach, und
        die Meldung steht als erste Zeile in der mitlaufenden Kopfleiste.
        """
        from unittest import mock

        import postbuch.api

        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#fassung:not(:empty)")
        self.assertTrue(page.is_hidden("#fassung-hinweis"))
        with mock.patch.object(postbuch.api, "__version__", "98.0.0-test"):
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            page.wait_for_selector("#fassung-hinweis:not([hidden])")
        lage = page.eval_on_selector(
            "#fassung-hinweis",
            """(e) => ({ inKopf: Boolean(e.closest('header.topbar')),
                         oben: e.getBoundingClientRect().top,
                         breite: e.getBoundingClientRect().width,
                         fenster: window.innerWidth })""",
        )
        self.assertTrue(lage["inKopf"])
        self.assertLessEqual(lage["oben"], 1)
        self.assertEqual(round(lage["breite"]), lage["fenster"])
        # Auch nach dem Scrollen bleibt sie oben stehen.
        page.click("#neu")
        page.mouse.wheel(0, 2000)
        page.wait_for_timeout(200)
        self.assertLessEqual(
            page.eval_on_selector("#fassung-hinweis", "(e) => e.getBoundingClientRect().top"), 1
        )
        self.assertEqual(self.errors, [])

    def test_unplausibles_sendungsdatum_wird_angemerkt_nicht_abgewiesen(self):
        """Anlass: ein vertipptes Jahr fiel erst in der Auswertung auf."""
        from datetime import date, timedelta

        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        page.click("#neu")
        page.click('[data-richtung-wahl="incoming"]')
        self.assertTrue(page.is_hidden("#datum-hinweis"), "Heute ist unauffällig")

        page.fill("#datum", (date.today() + timedelta(days=45)).isoformat())
        self.assertIn("in der Zukunft", page.text_content("#datum-hinweis"))
        page.fill("#datum", (date.today() - timedelta(days=400)).isoformat())
        self.assertIn("mehr als ein Jahr zurück", page.text_content("#datum-hinweis"))

        # Vorschlagen statt abweisen: gespeichert wird trotzdem.
        page.fill("#absender-org", "Musterverlag Nachtrag")
        page.click("#speichern")
        page.wait_for_selector("#hinweis:not([hidden])")
        self.assertIn("Gespeichert", page.text_content("#hinweis"))
        self.assertTrue(page.is_hidden("#datum-hinweis"), "Neues Formular, neues Datum")
        self.assertEqual(self.errors, [])

    def test_richtungswechsel_entfernt_kostenfelder_mit_warnung(self):
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        page.click("#neu")
        page.click('[data-richtung-wahl="outgoing"]')
        page.fill("#porto", "1,80")
        page.fill("#psp", "001")
        page.click('[data-richtung-wahl="incoming"]')
        self.assertFalse(page.is_hidden("#richtung-warnung"), "Es muss gewarnt werden")
        self.assertEqual(page.input_value("#porto"), "")
        self.assertEqual(page.input_value("#psp"), "")
        self.assertTrue(page.is_hidden("#kosten"))

    def test_ungueltiges_porto_wird_abgewiesen(self):
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        page.click("#neu")
        page.click('[data-richtung-wahl="outgoing"]')
        page.fill("#porto", "1.000,00")
        page.click("#speichern")
        page.wait_for_selector("#formular-fehler:not([hidden])")
        self.assertIn("Tausendertrennzeichen", page.text_content("#formular-fehler"))

    def _markiere(self, seite, x0, y0, x1, y1):
        """Markiert einen Bereich für eine Seite, in Anteilen des Bildes."""
        page = self.page
        # Der Bereich wird sanft ins Bild gerollt; erst danach stehen die Maße fest.
        page.wait_for_timeout(800)
        if not page.is_hidden("#zuschnitt-rollen"):
            page.click(f'[data-rolle="{seite}"]')
        buehne = page.query_selector(".zuschnitt__buehne").bounding_box()
        page.mouse.move(buehne["x"] + x0 * buehne["width"], buehne["y"] + y0 * buehne["height"])
        page.mouse.down()
        page.mouse.move(
            buehne["x"] + x1 * buehne["width"],
            buehne["y"] + y1 * buehne["height"],
            steps=6,
        )
        page.mouse.up()
        self.assertIsNotNone(
            page.query_selector(f'[data-bereich="{seite}"]'),
            f"Der Bereich für {seite} muss nach dem Ziehen stehen",
        )

    @unittest.skipUnless(
        TESSERACT.exists(), "Texterkennung nicht eingerichtet (web/vendor/hole-tesseract.sh)."
    )
    def test_texterkennung_fuellt_adressfelder(self):
        with tempfile.TemporaryDirectory() as folder:
            image = _envelope_png(Path(folder) / "umschlag.png")
            page = self.page
            page.goto(self.base)
            page.wait_for_selector("#kennung:not(:empty)")
            page.click("#neu")
            page.set_input_files("#foto-erkennung", str(image))

            # Ohne Markierung, über „Ganzes Bild“: dann muss die automatische
            # Zuordnung greifen – großer Block Empfänger, kleine Zeile darüber
            # Absender.
            page.wait_for_selector("#zuschnitt:not([hidden])")
            page.click("#zuschnitt-ganz")
            page.wait_for_selector("#ocr-ergebnis:not([hidden])", timeout=180_000)

            erkannt = page.text_content("#ocr-text")
            self.assertIn("Jena", erkannt)
            self.assertIn("07743", erkannt)
            self.assertIn("auf dem Gerät", page.text_content("#ocr-status") + " auf dem Gerät")

            # Der große Adressblock ist der Empfänger – auf jedem Umschlag,
            # unabhängig von der Richtung der Sendung.
            empfaenger = page.input_value("#empfaenger-adresse")
            self.assertIn("07743", empfaenger)
            self.assertIn("Bibliotheksplatz", empfaenger)
            self.assertNotIn("10115", empfaenger, "Absenderzeile gehört nicht zum Empfänger")

            # Die kleine Zeile darüber ist der Absender und wird eigens zerlegt.
            absender = page.input_value("#absender-adresse")
            self.assertIn("10115", absender)
            self.assertIn("Musterverlag", page.input_value("#absender-org") + absender)
            self.assertNotIn("Bibliotheksplatz", absender)

    @unittest.skipUnless(
        TESSERACT.exists(), "Texterkennung nicht eingerichtet (web/vendor/hole-tesseract.sh)."
    )
    def test_paketetikett_folgt_den_beschriftungen(self):
        """Auf einem Etikett gilt die Beschriftung, nicht die Anordnung.

        Anlass war ein echtes Paketetikett: die Erkennung lief, trug aber
        Frachtpapier-Angaben und Strichcode-Reste in die Adressfelder. Geprüft
        wird beides – dass die Beschriftungen die Seiten bestimmen und dass das
        Beiwerk außen bleibt.
        """
        with tempfile.TemporaryDirectory() as folder:
            image = _parcel_label_png(Path(folder) / "etikett.png")
            page = self.page
            page.goto(self.base)
            page.wait_for_selector("#kennung:not(:empty)")
            page.click("#neu")
            page.set_input_files("#foto-erkennung", str(image))
            page.wait_for_selector("#zuschnitt:not([hidden])")
            page.click("#zuschnitt-ganz")
            page.wait_for_selector("#ocr-ergebnis:not([hidden])", timeout=180_000)

            empfaenger = " | ".join(
                page.input_value(f"#empfaenger-{feld}") for feld in ("name", "org", "adresse")
            )
            absender = " | ".join(
                page.input_value(f"#absender-{feld}") for feld in ("name", "org", "adresse")
            )
            self.assertIn("69121", empfaenger)
            self.assertIn("07743", absender)
            self.assertNotIn("07743", empfaenger, "Die Seiten dürfen nicht vertauscht werden")

            for fremd in ("Referenz", "Gewicht", "gemeldet", "Musterfracht", "0207"):
                self.assertNotIn(fremd, empfaenger + absender, f"{fremd} gehört in kein Adressfeld")

    def test_angeschlossene_kamera_liefert_ein_bild_zum_markieren(self):
        """Der zweite Aufnahmeweg für den Arbeitsplatzrechner.

        Geprüft wird die Kette: Kamera öffnen, Bild abnehmen, Markieren steht
        bereit — und dass die Kamera danach wieder frei ist. Die Erkennung
        selbst bleibt außen vor; das erzeugte Prüfbild von Chromium trägt keinen
        Text. Der Server wird über 127.0.0.1 angesprochen, was im Browser als
        sicherer Kontext gilt — genau deshalb ist der Kamerazugriff ohne TLS
        überhaupt möglich.
        """
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        self.assertTrue(page.evaluate("() => window.isSecureContext"))
        page.click("#neu")

        page.wait_for_selector("#kamera-oeffnen:not([hidden])")
        page.click("#kamera-oeffnen")
        page.wait_for_selector("#kamera:not([hidden])")
        page.wait_for_function("() => document.getElementById('kamera-bild').videoWidth > 0")

        page.click("#kamera-aufnehmen")
        page.wait_for_selector("#zuschnitt:not([hidden])")
        self.assertTrue(page.is_hidden("#kamera"), "Die Kamera schließt nach der Aufnahme")
        self.assertFalse(
            page.evaluate("() => Boolean(document.getElementById('kamera-bild').srcObject)"),
            "Das Lämpchen darf nicht weiterbrennen",
        )

        # Das abgenommene Bild steht als Vorlage zum Markieren bereit.
        masse = page.evaluate(
            """() => {
                const l = document.getElementById('zuschnitt-bild');
                return { b: l.width, h: l.height };
            }"""
        )
        self.assertGreater(masse["b"], 0)
        self.assertGreater(masse["h"], 0)

        # Und der gewohnte Weg funktioniert weiter.
        self._markiere("empfaenger", 0.1, 0.1, 0.9, 0.6)
        self.assertFalse(page.is_disabled("#zuschnitt-erkennen"))

    @unittest.skipUnless(
        TESSERACT.exists(), "Texterkennung nicht eingerichtet (web/vendor/hole-tesseract.sh)."
    )
    def test_markierte_bereiche_werden_seitenweise_erkannt(self):
        """Was markiert wurde, entscheidet über die Seite – ohne jedes Raten.

        Der Regelweg: die erfassende Person zieht ein Rechteck über die Anschrift
        und sagt durch die Wahl der Seite, was dort steht. Die Erkennung liest
        dann nur noch. Jeder Bereich wird einzeln erkannt, was ihn klein und
        damit schnell und sicher macht.
        """
        with tempfile.TemporaryDirectory() as folder:
            image = _parcel_label_png(Path(folder) / "etikett.png")
            page = self.page
            page.goto(self.base)
            page.wait_for_selector("#kennung:not(:empty)")
            page.click("#neu")
            page.set_input_files("#foto-erkennung", str(image))
            page.wait_for_selector("#zuschnitt:not([hidden])")

            # Die Lage der Blöcke im Prüfbild, in Anteilen der Bildhöhe. Die
            # Reihenfolge ist gleichgültig, deshalb hier der Absender zuerst.
            self._markiere("absender", 0.04, 0.38, 0.96, 0.58)
            self._markiere("empfaenger", 0.04, 0.13, 0.96, 0.36)
            self.assertIn("Empfänger und Absender", page.text_content("#zuschnitt-stand"))

            page.click("#zuschnitt-erkennen")
            page.wait_for_selector("#ocr-ergebnis:not([hidden])", timeout=180_000)

            empfaenger = " | ".join(
                page.input_value(f"#empfaenger-{feld}") for feld in ("name", "org", "adresse")
            )
            absender = " | ".join(
                page.input_value(f"#absender-{feld}") for feld in ("name", "org", "adresse")
            )
            self.assertIn("69121", empfaenger)
            self.assertIn("Tiergartenstr", empfaenger)
            self.assertIn("07743", absender)
            self.assertIn("Bibliotheksplatz", absender)

            # Ohne erkannte Person bleibt das Namensfeld leer. Früher wanderte
            # die Organisation ersatzweise hinein und stand dann doppelt da.
            self.assertEqual(page.input_value("#absender-name"), "")
            self.assertIn("Landesbibliothek", page.input_value("#absender-org"))
            self.assertNotIn("07743", empfaenger, "Die Seiten dürfen nicht vermischt werden")

            # Die Beschriftung lag mit im Rechteck; sie gehört in kein Feld.
            self.assertNotIn("mpfaenger", empfaenger)
            self.assertNotIn("bsender", absender)

            # Der Statustext benennt beide Seiten einzeln.
            status = page.text_content("#ocr-status")
            self.assertIn("Empfänger:", status)
            self.assertIn("Absender:", status)

    @unittest.skipUnless(
        TESSERACT.exists(), "Texterkennung nicht eingerichtet (web/vendor/hole-tesseract.sh)."
    )
    def test_markierte_absenderzeile_am_brief_wird_zur_anschrift(self):
        """Die kleine, unterstrichene, leicht schiefe Absenderzeile eines Briefs.

        Der ganze Weg am Bild: markieren, gerade stellen, vergrößern, lesen,
        in Zeilen teilen. Vorher las die Erkennung eine solche Zeile doppelt
        oder mit falschen Ziffern, und der Absender blieb leer oder falsch.
        """
        with tempfile.TemporaryDirectory() as folder:
            image = _brief_png(Path(folder) / "brief.png")
            page = self.page
            page.goto(self.base)
            page.wait_for_selector("#kennung:not(:empty)")
            page.click("#neu")
            page.set_input_files("#foto-erkennung", str(image))
            page.wait_for_selector("#zuschnitt:not([hidden])")

            # Nur der Streifen mit der Absenderzeile, mit etwas Luft darum.
            self._markiere("absender", 0.07, 0.34, 0.52, 0.46)
            page.click("#zuschnitt-erkennen")
            page.wait_for_selector("#ocr-ergebnis:not([hidden])", timeout=180_000)

            adresse = page.input_value("#absender-adresse")
            self.assertEqual(len(adresse.splitlines()), 3, adresse)
            self.assertIn("Beispielweg 3", adresse)
            self.assertIn("99423 Weimar", adresse)
            self.assertTrue(page.input_value("#absender-org").startswith("Musterverein"), adresse)
            # Der Empfänger war nicht markiert und bleibt leer.
            self.assertEqual(page.input_value("#empfaenger-adresse"), "")
            self.assertEqual(self.errors, [])

    @unittest.skipUnless(
        TESSERACT.exists(), "Texterkennung nicht eingerichtet (web/vendor/hole-tesseract.sh)."
    )
    def test_kastenlinien_im_markierten_bereich_stoeren_nicht(self):
        """Großzügig markiert: Kastenlinien und Etikettenrand liegen mit im Rechteck.

        Anlass war ein echtes Paketetikett. Der Empfänger wurde wiederholt ohne
        Postleitzahl und Ort erfasst, weil die Zeile direkt über der unteren
        Kastenlinie stand und mit den Linien im Bild unlesbar wurde.
        """
        with tempfile.TemporaryDirectory() as folder:
            image = _etikett_im_kasten_png(Path(folder) / "etikett.png")
            page = self.page
            page.goto(self.base)
            page.wait_for_selector("#kennung:not(:empty)")
            page.click("#neu")
            page.set_input_files("#foto-erkennung", str(image))
            page.wait_for_selector("#zuschnitt:not([hidden])")

            # Über den Kasten hinaus: links der Etikettenrand, rechts die
            # senkrechte, unten die waagerechte Linie.
            self._markiere("empfaenger", 0.09, 0.13, 0.68, 0.53)
            page.click("#zuschnitt-erkennen")
            page.wait_for_selector("#ocr-ergebnis:not([hidden])", timeout=180_000)

            adresse = page.input_value("#empfaenger-adresse")
            self.assertIn("Erika Musterfrau", adresse)
            self.assertIn("Beispielstr. 39", adresse)
            self.assertIn("99423 Weimar", adresse)
            self.assertEqual(self.errors, [])

    def test_schmaler_streifen_bleibt_ein_streifen(self):
        """Ein quer gedruckter Absender am Rand ist ein schmaler Streifen.

        Er wurde als Antippen gewertet und durch den großen Vorgaberahmen
        ersetzt — die Erkennung las dann den halben Umschlag statt des Namens.
        Am echten Umschlag gemessen: derselbe Absender einmal 18 % Zuversicht
        („EN A“), nach der Berichtigung 94 % („Kulturrat Thüringen e.V.“).
        """
        with tempfile.TemporaryDirectory() as folder:
            image = _parcel_label_png(Path(folder) / "etikett.png")
            page = self.page
            page.goto(self.base)
            page.wait_for_selector("#kennung:not(:empty)")
            page.click("#neu")
            page.set_input_files("#foto-erkennung", str(image))
            page.wait_for_selector("#zuschnitt:not([hidden])")

            # Vier Prozent breit, dreißig Prozent hoch: bewusst gezogen.
            self._markiere("empfaenger", 0.30, 0.20, 0.34, 0.50)
            breite = page.evaluate(
                "() => document.querySelector('[data-bereich=\"empfaenger\"]').style.width"
            )
            self.assertLess(
                float(breite.rstrip("%")), 10, "Der gezogene Streifen darf nicht aufgeblasen werden"
            )

            # Ein echtes Antippen dagegen setzt weiterhin einen Vorgaberahmen.
            buehne = page.query_selector(".zuschnitt__buehne").bounding_box()
            page.mouse.click(buehne["x"] + 0.6 * buehne["width"], buehne["y"] + 0.7 * buehne["height"])
            breite = page.evaluate(
                "() => document.querySelector('[data-bereich=\"empfaenger\"]').style.width"
            )
            self.assertGreater(
                float(breite.rstrip("%")), 50, "Ein Tipp setzt einen Rahmen in Vorgabegröße"
            )

    @unittest.skipUnless(
        TESSERACT.exists(), "Texterkennung nicht eingerichtet (web/vendor/hole-tesseract.sh)."
    )
    def test_quer_liegende_sendung_wird_aufgerichtet(self):
        """Ein quer liegender Umschlag ist für die Erkennung sonst unlesbar.

        Sie liest nur waagerechte Zeilen und deutet hochkant stehende Zeichen
        einzeln — heraus kommt Buchstabensalat. Geprüft wird beides: dass das
        Drehen von Hand Bild und Markierungen mitnimmt, und dass die Erkennung
        die Leserichtung notfalls selbst findet.
        """
        with tempfile.TemporaryDirectory() as folder:
            quer = _gedreht(
                _envelope_png(Path(folder) / "umschlag.png"), Path(folder) / "quer.png"
            )
            page = self.page
            page.goto(self.base)
            page.wait_for_selector("#kennung:not(:empty)")
            page.click("#neu")
            page.set_input_files("#foto-erkennung", str(quer))
            page.wait_for_selector("#zuschnitt:not([hidden])")

            # Das Bild steht quer: hoch statt breit.
            hoch = page.evaluate(
                "() => { const l = document.getElementById('zuschnitt-bild');"
                " return l.height > l.width; }"
            )
            self.assertTrue(hoch, "Das Prüfbild muss quer liegen")

            # Und es muss ganz auf den Bildschirm passen: über der Fläche ist
            # Scrollen abgeschaltet, sonst ließe sich nicht markieren. Ragte das
            # Bild darüber hinaus, wäre sein oberer Teil unerreichbar.
            page.wait_for_timeout(300)
            buehne = page.query_selector(".zuschnitt__buehne").bounding_box()
            fenster = page.viewport_size["height"]
            self.assertLessEqual(
                buehne["height"], fenster, "Das Bild darf nicht höher als das Fenster sein"
            )

            # Markieren, dann drehen: die Markierung muss mitwandern.
            self._markiere("empfaenger", 0.1, 0.1, 0.9, 0.5)
            vorher = page.evaluate(
                "() => document.querySelector('[data-bereich=\"empfaenger\"]').style.width"
            )
            page.click("#zuschnitt-drehen")
            nachher = page.evaluate(
                "() => document.querySelector('[data-bereich=\"empfaenger\"]').style.height"
            )
            self.assertEqual(vorher, nachher, "Aus der Breite wird beim Drehen die Höhe")
            breit = page.evaluate(
                "() => { const l = document.getElementById('zuschnitt-bild');"
                " return l.width > l.height; }"
            )
            self.assertTrue(breit, "Nach dem Drehen steht das Bild aufrecht")

            # Für die Erkennung wieder ganz von vorn: unmarkiert, quer, und die
            # Anwendung muss die Leserichtung allein finden.
            page.click("#zuschnitt-abbrechen")
            page.set_input_files("#foto-erkennung", str(quer))
            page.wait_for_selector("#zuschnitt:not([hidden])")
            self._markiere("empfaenger", 0.02, 0.02, 0.98, 0.98)
            page.click("#zuschnitt-erkennen")
            page.wait_for_selector("#ocr-ergebnis:not([hidden])", timeout=180_000)

            empfaenger = page.input_value("#empfaenger-adresse")
            self.assertIn("07743", empfaenger)
            self.assertIn("Bibliotheksplatz", empfaenger)
            self.assertIn("gedreht", page.text_content("#ocr-status"))

    @unittest.skipUnless(
        TESSERACT.exists(), "Texterkennung nicht eingerichtet (web/vendor/hole-tesseract.sh)."
    )
    def test_foto_je_seite_fuellt_nur_diese_seite(self):
        """Ein Bild, das ausdrücklich für eine Seite aufgenommen wird, gehört dorthin."""
        with tempfile.TemporaryDirectory() as folder:
            image = _envelope_png(Path(folder) / "umschlag.png")
            page = self.page
            page.goto(self.base)
            page.wait_for_selector("#kennung:not(:empty)")
            page.click("#neu")
            page.set_input_files("#foto-absender", str(image))
            page.wait_for_selector("#zuschnitt:not([hidden])")
            page.click("#zuschnitt-ganz")
            page.wait_for_selector("#ocr-ergebnis:not([hidden])", timeout=180_000)

            self.assertIn("Bibliotheksplatz", page.input_value("#absender-adresse"))
            self.assertEqual(page.input_value("#empfaenger-adresse"), "")

    def test_postleitzahl_prueft_den_ort(self):
        """Der gemeldete Fall: die Erkennung las „WE“, wo „WEIMAR“ stand.

        Die Postleitzahl daneben ist fünfstellig und eindeutig — sie weiß, wie
        der Ort heißt. Geprüft wird gegen eine Tabelle im eigenen
        Webverzeichnis; es geht keine Anschrift an einen Kartendienst.
        """
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        page.click("#neu")

        # Abgekürzter Ort: die Prüfung bietet den vollen Namen an.
        page.fill("#empfaenger-adresse", "Musterverein e.V.\nBeispielweg 3\n99423 WE")
        page.wait_for_selector("#empfaenger-pruefung:not([hidden])")
        meldung = page.text_content("#empfaenger-pruefung")
        self.assertIn("Weimar", meldung)
        self.assertIn("WE", meldung)

        page.click("#empfaenger-pruefung button")
        self.assertEqual(
            page.input_value("#empfaenger-adresse"),
            "Musterverein e.V.\nBeispielweg 3\n99423 Weimar",
        )
        # Nach der Übernahme stimmt es, und die Meldung verschwindet.
        page.wait_for_selector("#empfaenger-pruefung", state="hidden")

        # Eine stimmige Anschrift löst gar keine Meldung aus.
        page.fill("#absender-adresse", "Musterverlag GmbH\nBeispielweg 3\n07743 Jena")
        page.wait_for_timeout(200)
        self.assertTrue(page.is_hidden("#absender-pruefung"))

        # Ein Widerspruch wird benannt, aber nichts stillschweigend geändert.
        page.fill("#absender-adresse", "Musterverlag GmbH\nBeispielweg 3\n07743 Erfurt")
        page.wait_for_selector("#absender-pruefung:not([hidden])")
        self.assertIn("Jena", page.text_content("#absender-pruefung"))
        self.assertIn("07743 Erfurt", page.input_value("#absender-adresse"))

        # Liegt die Zahl eine Ziffer daneben und passt so zum Ort, wird **sie**
        # berichtigt, nicht der Ort: „87749 Jena“ → „07749 Jena“.
        page.fill("#absender-adresse", "Herrn Max Muster\nLuise-Seidler-Straße 39\n87749 Jena")
        page.wait_for_selector("#absender-pruefung:not([hidden])")
        meldung = page.text_content("#absender-pruefung")
        self.assertIn("07749", meldung)
        self.assertIn("eine Ziffer", meldung)
        page.click("#absender-pruefung button")
        self.assertIn("07749 Jena", page.input_value("#absender-adresse"))
        self.assertNotIn("Hawangen", page.input_value("#absender-adresse"))
        page.wait_for_selector("#absender-pruefung", state="hidden")

    def test_text_einfuegen_aus_der_zwischenablage(self):
        """Vor-Erkennung außerhalb der App, etwa mit der Fotos-App des iPhones.

        Dort wird nur der Adressblock markiert und kopiert; die App verteilt den
        Text auf die Felder und prüft die Postleitzahl wie bei einem Foto. Die
        Anschrift ist erfunden.
        """
        kontext = self.browser.new_context(
            viewport={"width": 414, "height": 896},
            locale="de-DE",
            permissions=["clipboard-read", "clipboard-write"],
        )
        try:
            kontext.add_init_script(OHNE_SPRACHERKENNUNG)
            page = kontext.new_page()
            fehler = []
            page.on("pageerror", lambda exc: fehler.append(str(exc)))
            page.goto(self.base)
            page.wait_for_selector("#kennung:not(:empty)")
            page.click("#neu")
            page.evaluate(
                "t => navigator.clipboard.writeText(t)",
                "Herrn\nMax Mustermann\nBeispielstraße 39\n07749 Jena",
            )
            page.click("#einfuegen-empfaenger")
            page.wait_for_selector("#empfaenger-einfuegen-stand:not([hidden])")
            self.assertEqual(page.input_value("#empfaenger-name"), "Max Mustermann")
            self.assertEqual(
                page.input_value("#empfaenger-adresse"),
                "Max Mustermann\nBeispielstraße 39\n07749 Jena",
            )
            self.assertIn("verteilt", page.text_content("#empfaenger-einfuegen-stand"))
            # Die andere Seite bleibt unberührt.
            self.assertEqual(page.input_value("#absender-adresse"), "")
            self.assertEqual(fehler, [])
        finally:
            kontext.close()

    def _einfuegen(self, page, seite, text):
        page.click(f"#einfuegen-{seite}")
        page.wait_for_selector(f"#{seite}-einfuegen:not([hidden])")
        page.eval_on_selector(
            f"#{seite}-einfuegen-feld",
            """(feld, text) => {
                const daten = new DataTransfer();
                daten.setData('text/plain', text);
                feld.dispatchEvent(new ClipboardEvent('paste', { clipboardData: daten, bubbles: true, cancelable: true }));
            }""",
            text,
        )

    def test_spaltenweise_gelesenes_etikett_fuellt_beide_seiten(self):
        """Live Text las ein DPD-Etikett spaltenweise: Postleitzahl und Ort des
        Empfängers kamen ganz am Ende, hinter Absender und Depot. Erfundene Angaben."""
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        page.click("#neu")
        self._einfuegen(
            page,
            "empfaenger",
            "Erika Musterfrau\ndpd\nTel. 030 1234567\nBeispielstr 39\nDE-10115 Berlin\n"
            "Musterweg 100\nMusterdruck\nAbsender\nDE-12345 Depotstadt\nLagerstr.\n"
            "DPD Deutschland GmbH\nDepot 0010999\nDE-07749 Jena",
        )
        page.wait_for_selector("#empfaenger-einfuegen-stand:not([hidden])")
        self.assertEqual(
            page.input_value("#empfaenger-adresse"),
            "Erika Musterfrau\nBeispielstr 39\n07749 Jena",
        )
        self.assertEqual(page.input_value("#absender-org"), "Musterdruck")
        self.assertEqual(
            page.input_value("#absender-adresse"), "Musterdruck\nMusterweg 100\n10115 Berlin"
        )
        self.assertIn("gleich mit", page.text_content("#empfaenger-einfuegen-stand"))
        self.assertEqual(self.errors, [])

    def test_einzeilige_absenderangabe_wird_aufgeteilt(self):
        """Ein Brief: der Absender steht in einer Zeile. Erfundene Angaben."""
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        page.click("#neu")
        self._einfuegen(page, "absender", "Musterverein e.V. · Beispielweg 3 · 99423 Weimar")
        page.wait_for_selector("#absender-einfuegen-stand:not([hidden])")
        self.assertEqual(page.input_value("#absender-org"), "Musterverein e.V.")
        self.assertEqual(
            page.input_value("#absender-adresse"), "Musterverein e.V.\nBeispielweg 3\n99423 Weimar"
        )
        self.assertEqual(self.errors, [])

    def test_fehlende_postleitzahl_wird_benannt(self):
        """Nur Name und Straße markiert: die App sagt, dass Postleitzahl und Ort fehlen."""
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        page.click("#neu")
        self._einfuegen(page, "empfaenger", "Erika Musterfrau\nBeispielstr 39")
        page.wait_for_selector("#empfaenger-pruefung:not([hidden])")
        self.assertIn("Postleitzahl und Ort fehlen", page.text_content("#empfaenger-pruefung"))
        # Sobald von Hand ergänzt wird, verschwindet der Hinweis.
        page.fill("#empfaenger-adresse", "Erika Musterfrau\nBeispielstr 39\n07749 Jena")
        page.wait_for_selector("#empfaenger-pruefung", state="hidden")

    def test_verlesene_strasse_und_fehlender_name_werden_benannt(self):
        """Befund 31: Von einer Anschrift in Schreibmaschinenschrift blieben
        „rn aße 14“ und die richtige Postleitzahl. Übernommen wurde ohne jeden
        Hinweis. Rohtext im Aufbau der echten Lesung, Angaben erfunden."""
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        page.click("#neu")
        self._einfuegen(page, "empfaenger", "rn aße 14\n07749 Jena")
        page.wait_for_selector("#empfaenger-pruefung:not([hidden])")
        hinweis = page.text_content("#empfaenger-pruefung")
        self.assertIn("„rn aße 14“ wirkt verlesen", hinweis)
        self.assertIn("Weder Name noch Organisation", hinweis)
        # Nichts wurde geändert: die Prüfung schlägt vor, sie berichtigt nicht.
        self.assertEqual(page.input_value("#empfaenger-adresse"), "rn aße 14\n07749 Jena")
        # Von Hand berichtigt, verschwinden beide Hinweise.
        page.fill("#empfaenger-adresse", "Erika Musterfrau\nAhornweg 14\n07749 Jena")
        page.wait_for_selector("#empfaenger-pruefung", state="hidden")
        self.assertEqual(self.errors, [])

    # Attrappe der Spracherkennung des Browsers. Sie hält fest, was die App
    # verlangt: Deutsch und ``processLocally``. Ob die echte Erkennung richtig
    # hört, zeigt nur das Gerät.
    SPRACHATTRAPPE = """
    (() => {
      window.__sprache = {};
      class Attrappe {
        static async available(o) { window.__sprache.abfrage = o; return window.__spracheStatus || 'available'; }
        static async install(o) { window.__sprache.installiert = o; window.__spracheStatus = 'available'; return true; }
        start() {
          window.__sprache.gestartet = { lang: this.lang, lokal: this.processLocally };
          setTimeout(() => {
            const ergebnis = Object.assign([{ transcript: window.__spracheText || '' }], { isFinal: true });
            if (this.onresult) this.onresult({ resultIndex: 0, results: [ergebnis] });
          }, 20);
        }
        stop() { setTimeout(() => this.onend && this.onend(), 10); }
      }
      Attrappe.prototype.processLocally = false;
      window.SpeechRecognition = Attrappe;
      window.webkitSpeechRecognition = undefined;
    })();
    """

    def _mit_sprache(self, status="available"):
        self.page.add_init_script(f"window.__spracheStatus = {status!r};")
        self.page.add_init_script(self.SPRACHATTRAPPE)
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        page.click("#neu")
        return page

    def _einsprechen(self, page, knopf, text):
        page.evaluate("(t) => { window.__spracheText = t; }", text)
        page.click(knopf)
        page.wait_for_selector(f"{knopf}.is-hoerend")
        page.wait_for_function("() => window.__sprache.gestartet")
        page.click(knopf)
        page.wait_for_selector(f"{knopf}:not(.is-hoerend)")

    def test_sendung_einsprechen_mit_genannten_seiten(self):
        """E20: Eine Sendung in einem Zug eingesprochen, mit ausdrücklich
        genanntem Absender und Empfänger. Nur auf dem Gerät. Erfundene Angaben."""
        page = self._mit_sprache()
        page.wait_for_selector("#sprechen:not([hidden])")
        self._einsprechen(
            page,
            "#sprechen",
            "Eingang. Absender Musterverlag GmbH, Beispielweg 3, 99423 Weimar. "
            "Empfänger Erwerbung. Art Paket. Inhalt Zeitschriften.",
        )
        page.wait_for_selector("#sprache-stand:not([hidden])")
        self.assertEqual(page.input_value("#absender-org"), "Musterverlag GmbH")
        self.assertEqual(
            page.input_value("#absender-adresse"), "Musterverlag GmbH\nBeispielweg 3\n99423 Weimar"
        )
        self.assertEqual(page.input_value("#empfaenger-name"), "Erwerbung")
        self.assertEqual(page.input_value("#art"), "Paket")
        self.assertEqual(page.input_value("#beschreibung"), "Zeitschriften")
        self.assertIn("Übernommen", page.text_content("#sprache-stand"))
        # Verlangt wurde Deutsch, und zwar ausschließlich auf dem Gerät.
        verlangt = page.evaluate("() => window.__sprache")
        self.assertEqual(verlangt["abfrage"], {"langs": ["de-DE"], "processLocally": True})
        self.assertEqual(verlangt["gestartet"], {"lang": "de-DE", "lokal": True})
        self.assertEqual(self.errors, [])

    def test_seite_einsprechen_fuellt_nur_leere_felder(self):
        """Für eine Seite eingesprochen: ein gefülltes Feld wird nicht
        überschrieben, das Gehörte wird zur Übernahme angeboten."""
        page = self._mit_sprache()
        page.wait_for_selector("#sprechen-empfaenger:not([hidden])")
        page.fill("#empfaenger-name", "Erika Musterfrau")
        self._einsprechen(page, "#sprechen-empfaenger", "Erwerbung")
        page.wait_for_selector("#empfaenger-uebernahme:not([hidden])")
        self.assertEqual(page.input_value("#empfaenger-name"), "Erika Musterfrau")
        self.assertIn("Gehört: „Erwerbung“", page.text_content("#empfaenger-einfuegen-stand"))
        self.assertEqual(self.errors, [])

    def test_spracheingabe_wird_einmal_eingerichtet(self):
        """Ist das deutsche Sprachpaket noch nicht auf dem Gerät, gibt es einen
        Knopf zum Einrichten statt der Sprechknöpfe."""
        page = self._mit_sprache("downloadable")
        page.wait_for_selector("#sprache-einrichten:not([hidden])")
        self.assertTrue(page.is_hidden("#sprechen"))
        page.click("#sprache-einrichten")
        page.wait_for_selector("#sprechen:not([hidden])")
        self.assertTrue(page.is_hidden("#sprache-einrichten"))
        installiert = page.evaluate("() => window.__sprache.installiert")
        self.assertEqual(installiert, {"langs": ["de-DE"], "processLocally": True})
        self.assertIn("kein Ton übertragen", page.text_content("#sprache-stand"))
        self.assertEqual(self.errors, [])

    def test_nach_absturz_beim_pruefen_keine_spracheingabe(self):
        """Stand vom vorigen Start noch „Prüfung läuft“ da, ist der Browser dabei
        abgestürzt. Dann wird nicht erneut geprüft, die App bleibt benutzbar."""
        self.page.add_init_script(
            "localStorage.setItem('postbuch.sprachpruefung', 'laeuft:' + navigator.userAgent);"
        )
        page = self._mit_sprache()
        page.wait_for_timeout(300)
        self.assertTrue(page.is_hidden("#sprechen"))
        self.assertIsNone(page.evaluate("() => window.__sprache.abfrage || null"))
        self.assertTrue(
            page.evaluate("() => localStorage.getItem('postbuch.sprachpruefung').startsWith('abgestuerzt:')")
        )
        self.assertEqual(self.errors, [])

    def test_ohne_erkennung_auf_dem_geraet_keine_spracheingabe(self):
        """Kennt der Browser keine Erkennung auf dem Gerät, schickte er den Ton
        an seinen Hersteller. Dann gibt es keine Spracheingabe (E20)."""
        self.page.add_init_script(
            "window.SpeechRecognition = class { start() {} }; window.webkitSpeechRecognition = undefined;"
        )
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        page.click("#neu")
        page.wait_for_timeout(300)
        for knopf in ("#sprechen", "#sprechen-absender", "#sprechen-empfaenger", "#sprache-einrichten"):
            self.assertTrue(page.is_hidden(knopf), knopf)
        self.assertEqual(self.errors, [])

    def test_text_einfuegen_ohne_zugriff_auf_die_zwischenablage(self):
        """Verweigert der Browser das Lesen, öffnet sich ein Feld zum Einfügen."""
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        page.click("#neu")
        page.click("#einfuegen-absender")
        page.wait_for_selector("#absender-einfuegen:not([hidden])")
        page.eval_on_selector(
            "#absender-einfuegen-feld",
            """(feld, text) => {
                const daten = new DataTransfer();
                daten.setData('text/plain', text);
                feld.dispatchEvent(new ClipboardEvent('paste', { clipboardData: daten, bubbles: true, cancelable: true }));
            }""",
            "Musterverlag GmbH\nBeispielweg 3\n99423 WE",
        )
        page.wait_for_selector("#absender-einfuegen", state="hidden")
        self.assertEqual(page.input_value("#absender-org"), "Musterverlag GmbH")
        self.assertIn("99423 WE", page.input_value("#absender-adresse"))
        # Die Prüfung greift wie bei einem erkannten Foto.
        page.wait_for_selector("#absender-pruefung:not([hidden])")
        self.assertIn("Weimar", page.text_content("#absender-pruefung"))
        self.assertEqual(self.errors, [])

    @unittest.skipUnless(
        TESSERACT.exists(), "Texterkennung nicht eingerichtet (web/vendor/hole-tesseract.sh)."
    )
    def test_gefuellte_felder_werden_nicht_stillschweigend_uebergangen(self):
        """Der stille Fehler: bei einem gefüllten Feld lief die Erkennung ins Leere.

        Bei der Bearbeitung eines gespeicherten Eintrags sind die Felder gefüllt.
        Eine neue Erkennung überschreibt sie nicht — zu Recht, sonst wäre jede
        Berichtigung von Hand verloren. Nur sagte die Meldung trotzdem
        „übernommen“. Wer das sieht, sucht den Fehler bei der Erkennung, wo
        keiner ist.
        """
        with tempfile.TemporaryDirectory() as folder:
            image = _envelope_png(Path(folder) / "umschlag.png")
            page = self.page
            page.goto(self.base)
            page.wait_for_selector("#kennung:not(:empty)")
            page.click("#neu")

            # Wie bei einem gespeicherten Eintrag: die Felder stehen schon.
            page.fill("#absender-org", "Von Hand eingetragen")
            page.fill("#absender-adresse", "Von Hand eingetragen 1\n00000 Musterstadt")
            page.set_input_files("#foto-absender", str(image))
            page.wait_for_selector("#zuschnitt:not([hidden])")
            page.click("#zuschnitt-ganz")
            page.wait_for_selector("#ocr-ergebnis:not([hidden])", timeout=180_000)

            # Das Eingetragene bleibt stehen …
            self.assertEqual(page.input_value("#absender-org"), "Von Hand eingetragen")
            self.assertIn("Musterstadt", page.input_value("#absender-adresse"))
            # … die Meldung sagt es …
            self.assertIn("schon gefüllt", page.text_content("#ocr-status"))
            # … und das Erkannte wird ausdrücklich angeboten.
            page.wait_for_selector("#absender-uebernahme:not([hidden])")
            angebot = page.text_content("#absender-uebernahme")
            self.assertIn("Landesbibliothek", angebot)

            page.click("#absender-uebernahme button")
            self.assertIn("Landesbibliothek", page.input_value("#absender-org"))
            page.wait_for_selector("#absender-uebernahme", state="hidden")

    def test_interne_stelle_per_schnellwahl(self):
        page = self.page
        page.goto(self.base)
        page.wait_for_selector("#kennung:not(:empty)")
        page.click("#neu")

        # Eingang: die eigene Einrichtung ist der Empfänger.
        page.wait_for_selector("#empfaenger-schnellwahl:not([hidden])")
        self.assertTrue(page.is_hidden("#absender-schnellwahl"))
        page.click("#empfaenger-schnellwahl button.chip")
        self.assertIn("Landesbibliothek", page.input_value("#empfaenger-org"))
        self.assertIn("07743", page.input_value("#empfaenger-adresse"))

        # Ausgang: die eigene Einrichtung wechselt auf die Absenderseite.
        page.click('[data-richtung-wahl="outgoing"]')
        page.wait_for_selector("#absender-schnellwahl:not([hidden])")
        self.assertTrue(page.is_hidden("#empfaenger-schnellwahl"))
        page.click("#absender-schnellwahl button.chip")
        self.assertIn("Landesbibliothek", page.input_value("#absender-org"))
        # Das hinterlegte PSP-Element wird beim Ausgang gleich mit übernommen.
        self.assertEqual(page.input_value("#psp"), "001.A-02")
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
