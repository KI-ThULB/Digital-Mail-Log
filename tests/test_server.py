"""Prüfungen des Entwicklungsservers.

Geprüft wird die Auskunft über die eigenen Adressen. Das klingt nebensächlich,
war aber im Test die Ursache einer verlorenen halben Stunde: bei aktivem VPN
nannte der Server die Tunneladresse, und die ist vom Telefon im WLAN nicht
erreichbar. Die Textverarbeitung ist deshalb eigens prüfbar gebaut — ohne Netz,
ohne Betriebssystemabhängigkeit.
"""

from __future__ import annotations

import unittest

from postbuch.server import _einordnung, schnittstellen_aus_text

IFCONFIG_MACOS = """lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tether aa:bb:cc:dd:ee:ff
\tinet6 fe80::1cbd:4bff:fe3a:1%en0 prefixlen 64 secured scopeid 0xb
\tinet 192.168.178.43 netmask 0xffffff00 broadcast 192.168.178.255
utun4: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1400
\tinet 10.231.244.59 --> 10.231.244.59 netmask 0xffffffff
"""

IP_LINUX = (
    "1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever\n"
    "2: eth0    inet 192.168.1.20/24 brd 192.168.1.255 scope global eth0\\   valid_lft forever\n"
    "3: wg0    inet 10.8.0.2/32 scope global wg0\\       valid_lft forever\n"
)


class Schnittstellen(unittest.TestCase):
    def test_ifconfig_der_macos_form(self):
        self.assertEqual(
            schnittstellen_aus_text(IFCONFIG_MACOS),
            [("en0", "192.168.178.43"), ("utun4", "10.231.244.59")],
        )

    def test_ip_der_linux_form(self):
        self.assertEqual(
            schnittstellen_aus_text(IP_LINUX),
            [("eth0", "192.168.1.20"), ("wg0", "10.8.0.2")],
        )

    def test_rueckkanal_bleibt_aussen_vor(self):
        """127.0.0.1 ist keine Adresse, die ein anderes Gerät erreichen kann."""
        for text in (IFCONFIG_MACOS, IP_LINUX):
            for _, adresse in schnittstellen_aus_text(text):
                self.assertFalse(adresse.startswith("127."))

    def test_leerer_text_ergibt_nichts(self):
        self.assertEqual(schnittstellen_aus_text(""), [])
        self.assertEqual(schnittstellen_aus_text("kein Netz\nirgendwas"), [])

    def test_sackgassen_werden_als_solche_benannt(self):
        """Zwei Adressbereiche sehen aus wie ein Netz und sind keines.

        192.0.0.2 vergibt macOS sich selbst, wenn der Hotspot nur IPv6 spricht.
        Die Adresse steht in `ifconfig` wie jede andere, ist aber von außen
        unerreichbar — im Test genau die verlorene halbe Stunde.
        """
        hotspot = _einordnung("en0", "192.0.0.2")
        self.assertIn("NICHT erreichbar", hotspot)
        self.assertIn("Maximale Kompatibilität", hotspot)
        self.assertIn("ohne Netzkonfiguration", _einordnung("en1", "169.254.12.7"))
        # Eine gewöhnliche Adresse bleibt davon unberührt.
        self.assertIn("lokales Netz", _einordnung("en0", "172.20.10.2"))

    def test_einordnung_benennt_tunnel_und_lokales_netz(self):
        self.assertIn("VPN", _einordnung("utun4"))
        self.assertIn("VPN", _einordnung("wg0"))
        self.assertIn("VPN", _einordnung("ipsec0"))
        self.assertIn("lokales Netz", _einordnung("en0"))
        self.assertIn("lokales Netz", _einordnung("wlan0"))
        self.assertEqual(_einordnung("bridge100"), "unklar")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


class WebAppFuerGunicorn(unittest.TestCase):
    """``create_web_app`` liefert Seite und Schnittstelle aus einem Prozess.

    Anlass: Testbetrieb auf einem Mac ohne vorgelagerten Webserver. Geprüft
    wird, dass die Rollendatei greift und die Seite ihre Kopffelder trägt.
    """

    def aufruf(self, app, pfad):
        import io
        from wsgiref.util import setup_testing_defaults

        environ = {}
        setup_testing_defaults(environ)
        environ["PATH_INFO"] = pfad
        environ["wsgi.input"] = io.BytesIO()
        antwort = {}

        def start_response(status, kopf):
            antwort["status"] = int(status.split()[0])
            antwort["kopf"] = dict(kopf)

        rumpf = b"".join(app(environ, start_response))
        return antwort["status"], antwort["kopf"], rumpf

    def test_seite_und_schnittstelle_mit_rollendatei(self):
        import json
        import os
        import tempfile
        from pathlib import Path
        from unittest import mock

        from postbuch import __version__
        from postbuch.server import create_web_app

        with tempfile.TemporaryDirectory() as tmp:
            rollen = Path(tmp) / "rollen.json"
            rollen.write_text('{"testperson": "verwalten"}', encoding="utf-8")
            umgebung = {
                "POSTBUCH_DB": str(Path(tmp) / "t.sqlite3"),
                "POSTBUCH_FOTOS": str(Path(tmp) / "fotos"),
                "POSTBUCH_ROLLEN": str(rollen),
                "POSTBUCH_DEV_USER": "testperson",
            }
            with mock.patch.dict(os.environ, umgebung), self.assertLogs("postbuch", "WARNING"):
                app = create_web_app()
            try:
                status, kopf, rumpf = self.aufruf(app, "/")
                self.assertEqual(status, 200)
                self.assertIn(b"Digitales Postbuch", rumpf)
                self.assertIn("frame-ancestors 'none'", kopf["Content-Security-Policy"])

                status, _, rumpf = self.aufruf(app, "/api/v1/session")
                sitzung = json.loads(rumpf)
                self.assertEqual(sitzung["actor"], "testperson")
                self.assertIn("admin", sitzung["rights"])
                self.assertEqual(sitzung["version"], __version__)
            finally:
                app.app.store.close()


class EntwicklungsserverMitThreads(unittest.TestCase):
    """Eine offene, nie benutzte Verbindung darf andere nicht aufhalten.

    Anlass: Der Entwicklungsserver bediente Verbindungen nacheinander. Chrome
    öffnet Verbindungen auf Vorrat, und seit der Service Worker die
    Texterkennung beim Installieren mitholt, auch mehrere zugleich. Eine davon
    hielt die Seite bis zur Frist von 30 Sekunden an.
    """

    def test_haengende_verbindung_haelt_andere_nicht_auf(self):
        import socket
        import threading
        import time
        import urllib.request

        from postbuch.api import Application
        from postbuch.server import baue_server
        from postbuch.storage import Store

        store = Store(":memory:")
        server = baue_server("127.0.0.1", 0, Application(store, development_user="t"))
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with socket.create_connection(("127.0.0.1", port)):
                time.sleep(0.2)  # angenommen, aber kein Byte gesendet
                beginn = time.monotonic()
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=5) as antwort:
                    self.assertEqual(antwort.status, 200)
                self.assertLess(time.monotonic() - beginn, 2)
        finally:
            server.shutdown()
            server.server_close()
            store.close()


class Zwischenspeicher(unittest.TestCase):
    """Jedes Skript der Web-App steht in der Liste des Service Workers.

    Anlass: Mit der Spracheingabe kam ``js/sprache.js`` hinzu, und ``app.js``
    lädt es. Fehlt eine solche Datei im Zwischenspeicher, startet die App ohne
    Netz nicht mehr, und das fiele erst offline auf.
    """

    def test_alle_skripte_werden_vorgehalten(self):
        from pathlib import Path

        web = Path(__file__).resolve().parent.parent / "web"
        liste = (web / "sw.js").read_text(encoding="utf-8")
        for skript in sorted((web / "js").glob("*.js")):
            with self.subTest(skript=skript.name):
                self.assertIn(f"'js/{skript.name}'", liste)
