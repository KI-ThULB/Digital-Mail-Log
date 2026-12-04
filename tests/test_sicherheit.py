"""Regressionstests der Sicherheitsprüfung nach OWASP Top 10:2025 vom 03.12.2026.

Jeder Test hält einen Befund aus ``docs/SICHERHEIT.md`` fest (Kürzel S01 ff.).
Die meisten fanden sich im Chaos-Lauf (``werkzeuge/chaos.py``), einige beim
Lesen des Codes. Alle Daten sind erfunden.
"""

from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock
from wsgiref.util import setup_testing_defaults

from postbuch.api import Application, create_app, load_roles
from postbuch.domain import Contact, Fields, ValidationError, VersionConflict, check_id
from postbuch.server import CONTENT_SECURITY_POLICY, StaticFiles, _Handler
from postbuch.storage import IntegrityProblem, Store, StorageUnavailable

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
PDF = b"%PDF-1.4\n%%EOF\n"


class Klient:
    def __init__(self, app, user="postst"):
        self.app = app
        self.user = user

    def __call__(self, method, path, body=None, content_type="application/json", user=..., kopf=None):
        environ = {}
        setup_testing_defaults(environ)
        environ["REQUEST_METHOD"] = method
        path, _, query = path.partition("?")
        environ["PATH_INFO"] = path
        environ["QUERY_STRING"] = query
        person = self.user if user is ... else user
        if person is not None:
            environ["HTTP_X_REMOTE_USER"] = person
        for name, wert in (kopf or {}).items():
            environ["HTTP_" + name.upper().replace("-", "_")] = wert
        raw = json.dumps(body).encode("utf-8") if isinstance(body, (dict, list)) else (body or b"")
        environ["CONTENT_LENGTH"] = str(len(raw))
        environ["CONTENT_TYPE"] = content_type
        environ["wsgi.input"] = io.BytesIO(raw)
        captured = {}

        def start_response(status, headers):
            captured["status"] = int(status.split()[0])
            captured["headers"] = dict(headers)

        data = b"".join(self.app(environ, start_response))
        if captured["headers"].get("Content-Type", "").startswith("application/json"):
            return captured["status"], json.loads(data.decode("utf-8")), captured["headers"]
        return captured["status"], data, captured["headers"]


class Grundlage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ordner = Path(self.tmp.name)
        self.store = Store(str(self.ordner / "postbuch.sqlite3"), photo_dir=str(self.ordner / "fotos"))
        self.app = Application(
            self.store, roles={"leitung": "verwalten", "gast": "lesen", "postst": "erfassen"},
            default_role="erfassen",
        )
        self.call = Klient(self.app)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def eintrag(self, **felder):
        status, body, _ = self.call(
            "POST", "/api/v1/entries",
            {"direction": "outgoing", "recipient": {"name": "Erika Musterfrau"}, "postage_cents": 85,
             "shipment_date": "2026-12-03", **felder},
        )
        self.assertEqual(status, 201, body)
        return body


class S01Fotoablage(Grundlage):
    """Pfad-Durchgriff über die Foto-Kennung (A01 Zugriffskontrolle)."""

    def test_kennungen_mit_pfadanteilen_werden_abgewiesen(self):
        entry = self.eintrag()
        for kennung in ("../ausbruch", "../../tmp/ausbruch", "/tmp/ausbruch", "unter/ordner", ".", ".."):
            status, _, _ = self.call(
                "POST", f"/api/v1/entries/{entry['id']}/photos?id={kennung}", PNG, "image/png"
            )
            self.assertEqual(status, 422, kennung)
        self.assertEqual([p.name for p in self.ordner.iterdir()].count("ausbruch.png"), 0)
        self.assertFalse(Path("/tmp/ausbruch.png").exists())
        self.assertEqual(list((self.ordner / "fotos").iterdir()), [])

    def test_fremdes_foto_laesst_sich_nicht_ueberschreiben(self):
        entry = self.eintrag()
        status, foto, _ = self.call(
            "POST", f"/api/v1/entries/{entry['id']}/photos?id=beleg-1", PNG, "image/png"
        )
        self.assertEqual(status, 201)
        anders = PNG + b"verfaelscht"
        for kennung in ("./beleg-1", "beleg-1"):
            status, _, _ = self.call(
                "POST", f"/api/v1/entries/{entry['id']}/photos?id={kennung}", anders, "image/png"
            )
            self.assertEqual(status, 422, kennung)
        status, daten, _ = self.call("GET", "/api/v1/photos/beleg-1")
        self.assertEqual(daten, PNG)

    def test_gleiches_foto_zweimal_ist_eines(self):
        entry = self.eintrag()
        for _ in range(2):
            status, foto, _ = self.call(
                "POST", f"/api/v1/entries/{entry['id']}/photos?id=beleg-2", PNG, "image/png"
            )
            self.assertEqual(status, 201)
        self.assertEqual(len(self.store.get_entry(entry["id"]).photos), 1)

    def test_kennungen_im_pfad_der_abfrage(self):
        status, _, _ = self.call("GET", "/api/v1/photos/a%0d%0aX-Eingeschleust:%201")
        self.assertEqual(status, 404)


class S02Dateiinhalt(Grundlage):
    """Inhalt passt nicht zur angegebenen Art (A06 Entwurf, A08 Integrität)."""

    def test_html_als_bild_wird_abgewiesen(self):
        entry = self.eintrag()
        status, body, _ = self.call(
            "POST", f"/api/v1/entries/{entry['id']}/photos", b"<html><script>x</script>", "image/png"
        )
        self.assertEqual(status, 422)
        self.assertIn("kein image/png", body["error"])

    def test_pdf_wird_heruntergeladen_nicht_angezeigt(self):
        entry = self.eintrag()
        _, foto, _ = self.call("POST", f"/api/v1/entries/{entry['id']}/photos", PDF, "application/pdf")
        _, _, kopf = self.call("GET", f"/api/v1/photos/{foto['id']}")
        self.assertTrue(kopf["Content-Disposition"].startswith("attachment;"))
        self.assertIn("sandbox", kopf["Content-Security-Policy"])

    def test_veraenderte_fotodatei_wird_nicht_ausgeliefert(self):
        entry = self.eintrag()
        _, foto, _ = self.call("POST", f"/api/v1/entries/{entry['id']}/photos", PNG, "image/png")
        (self.ordner / "fotos" / f"{foto['id']}.png").write_bytes(PNG + b"nachtraeglich")
        with self.assertRaises(IntegrityProblem):
            self.store.photo_bytes(foto["id"])
        with self.assertLogs("postbuch", "ERROR"):
            status, body, _ = self.call("GET", f"/api/v1/photos/{foto['id']}")
        self.assertEqual(status, 500)
        self.assertEqual(body["code"], "integrity")


class S03Csrf(Grundlage):
    """Schreibzugriffe von fremden Seiten, CSRF (A01 Zugriffskontrolle)."""

    def test_json_nur_mit_passendem_inhaltstyp(self):
        status, _, _ = self.call(
            "POST", "/api/v1/entries", {"direction": "incoming"}, content_type="text/plain"
        )
        self.assertEqual(status, 415)
        status, _, _ = self.call(
            "POST", "/api/v1/sync", {"operations": []}, content_type="application/x-www-form-urlencoded"
        )
        self.assertEqual(status, 415)

    def test_fremde_seite_wird_abgewiesen(self):
        for herkunft in ("cross-site", "same-site"):
            with self.assertLogs("postbuch", "WARNING"):
                status, _, _ = self.call(
                    "POST", "/api/v1/entries", {"direction": "incoming"}, kopf={"Sec-Fetch-Site": herkunft}
                )
            self.assertEqual(status, 403, herkunft)

    def test_eigene_seite_darf_schreiben(self):
        status, _, _ = self.call(
            "POST", "/api/v1/entries", {"direction": "incoming"}, kopf={"Sec-Fetch-Site": "same-origin"}
        )
        self.assertEqual(status, 201)

    def test_lesen_bleibt_von_ueberall_moeglich_aber_nicht_einbettbar(self):
        status, _, kopf = self.call("GET", "/api/v1/session", kopf={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(status, 200)
        self.assertEqual(kopf["X-Frame-Options"], "DENY")
        self.assertIn("frame-ancestors 'none'", kopf["Content-Security-Policy"])
        self.assertEqual(kopf["Referrer-Policy"], "no-referrer")


class S04Export(Grundlage):
    """Formeln im CSV-Export (A05 Injektion)."""

    def test_formeln_werden_als_text_exportiert(self):
        self.eintrag(
            recipient={"name": '=HYPERLINK("http://example.invalid","x")', "organisation": "+SUMME(1)"},
            description="@HEUTE()",
            psp_element="=1+2",
        )
        _, daten, _ = self.call("GET", "/api/v1/export.csv")
        zeilen = list(csv.reader(io.StringIO(daten.decode("utf-8-sig")), delimiter=";"))
        for zelle in zeilen[1]:
            self.assertFalse(zelle.startswith(("=", "+", "-", "@")), zelle)
        self.assertIn("'=1+2", zeilen[1])
        self.assertIn("'@HEUTE()", zeilen[1])


class S05Rollen(unittest.TestCase):
    """Rechtevergabe bei Fehlern offen, Kennung gekürzt (A02 Konfiguration, A07 Anmeldung)."""

    def test_fehlende_rollendatei_bricht_den_start_ab(self):
        with self.assertRaises(RuntimeError):
            load_roles("/gibt/es/nicht/rollen.json")

    def test_unbekannte_rolle_bricht_den_start_ab(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as datei:
            json.dump({"erika": "admin"}, datei)
        try:
            with self.assertRaises(RuntimeError):
                load_roles(datei.name)
        finally:
            os.unlink(datei.name)

    def test_vorgabe_ist_lesen(self):
        with tempfile.TemporaryDirectory() as tmp:
            umgebung = {"POSTBUCH_DB": str(Path(tmp) / "p.sqlite3"), "POSTBUCH_FOTOS": str(Path(tmp) / "f")}
            with mock.patch.dict(os.environ, umgebung, clear=False):
                os.environ.pop("POSTBUCH_STANDARDROLLE", None)
                os.environ.pop("POSTBUCH_DEV_USER", None)
                os.environ.pop("POSTBUCH_ROLLEN", None)
                app = create_app()
            try:
                with self.assertLogs("postbuch", "WARNING"):
                    status, _, _ = Klient(app, user="neu.angemeldet")(
                        "POST", "/api/v1/entries", {"direction": "incoming"}
                    )
                self.assertEqual(status, 403)
            finally:
                app.store.close()

    def test_ungueltige_benutzerkennung(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(str(Path(tmp) / "p.sqlite3"))
            try:
                app = Application(store, default_role="erfassen")
                for kennung in ("a\x01b", "x" * 129):
                    with self.assertLogs("postbuch", "WARNING"):
                        status, _, _ = Klient(app, user=kennung)("GET", "/api/v1/session")
                    self.assertEqual(status, 401, repr(kennung)[:20])
            finally:
                store.close()


class S06Eingaben(Grundlage):
    """Eingaben, die zu Serverfehlern führten (A10 Ausnahmebehandlung)."""

    def test_tief_verschachteltes_json(self):
        status, _, _ = self.call("POST", "/api/v1/sync", b"[" * 100_000 + b"]" * 100_000)
        self.assertEqual(status, 400)

    def test_zahl_mit_tausenden_stellen(self):
        status, _, _ = self.call("POST", "/api/v1/sync", b'{"operations": [' + b"9" * 6000 + b"]}")
        self.assertEqual(status, 400)

    def test_ueberlauf_im_blaettern(self):
        status, _, _ = self.call("GET", "/api/v1/entries?offset=99999999999999999999999")
        self.assertEqual(status, 400)
        status, _, _ = self.call("GET", "/api/v1/entries?offset=999999999")
        self.assertEqual(status, 200)

    def test_zu_viele_suchwoerter(self):
        status, _, _ = self.call("GET", "/api/v1/entries?query=" + "+".join(["wort"] * 21))
        self.assertEqual(status, 422)

    def test_einzelnes_ersatzzeichen(self):
        status, _, _ = self.call(
            "POST", "/api/v1/entries", b'{"direction": "incoming", "description": "\\ud800"}'
        )
        self.assertEqual(status, 422)

    def test_kontakt_mit_falschen_typen(self):
        for nutzlast in ({"name": "Max", "aliases": 5}, {"name": "Max", "id": {"a": 1}},
                         {"name": "Max", "id": "../x"}):
            status, _, _ = self.call("POST", "/api/v1/contacts", nutzlast)
            self.assertEqual(status, 422, nutzlast)

    def test_eintrag_mit_ungueltiger_kennung(self):
        for kennung in ({"a": 1}, ["x"], 5, "../x", "x" * 65):
            status, _, _ = self.call(
                "POST", "/api/v1/entries", {"id": kennung, "direction": "incoming"}
            )
            self.assertEqual(status, 422, kennung)


class S07Warteschlange(Grundlage):
    """Ein Vorgang darf nie die ganze Übertragung blockieren (A10 Ausnahmebehandlung)."""

    def test_giftige_vorgaenge_werden_einzeln_abgewiesen(self):
        gut = {"direction": "incoming", "sender": {"name": "Max Mustermann"}}
        status, body, _ = self.call("POST", "/api/v1/sync", {"operations": [
            {"op": "create", "id": {"nicht": "text"}, "data": gut},
            {"op": "create", "id": ["liste"], "data": gut},
            {"op": "create", "id": "neu-1", "data": "abc"},
            {"op": "create", "id": "neu-2", "data": {**gut, "sender": ["liste"]}},
            {"op": "update", "id": 12345, "expected_version": 1, "data": gut},
            {"op": "cancel", "id": "neu-3", "expected_version": "eins", "reason": "x"},
            "kein Objekt",
            {"op": "create", "id": "gut-1", "client_ref": "g", "data": gut},
        ]})
        self.assertEqual(status, 200)
        stati = [r["status"] for r in body["results"]]
        self.assertEqual(stati, ["rejected"] * 7 + ["ok"])

    def test_gesperrte_datenbank_ist_vorruebergehend(self):
        sperre = sqlite3.connect(self.ordner / "postbuch.sqlite3", isolation_level=None)
        self.store._db.execute("PRAGMA busy_timeout = 50")
        sperre.execute("BEGIN EXCLUSIVE")
        try:
            with self.assertLogs("postbuch", "WARNING"):
                status, body, _ = self.call("POST", "/api/v1/sync", {"operations": [
                    {"op": "create", "id": "w-1", "client_ref": "a", "data": {"direction": "incoming"}},
                    {"op": "create", "id": "w-2", "client_ref": "b", "data": {"direction": "incoming"}},
                ]})
            self.assertEqual(status, 200)
            self.assertEqual([r["status"] for r in body["results"]], ["retry", "retry"])
            with self.assertLogs("postbuch", "WARNING"):
                status, body, kopf = self.call("POST", "/api/v1/entries", {"direction": "incoming"})
            self.assertEqual(status, 503)
            self.assertEqual(body["code"], "retry")
            self.assertEqual(kopf["Retry-After"], "5")
        finally:
            sperre.execute("ROLLBACK")
            sperre.close()

    def test_ausgefallene_fotoablage_ist_vorruebergehend(self):
        entry = self.eintrag()
        ablage = self.ordner / "fotos"
        ablage.rename(self.ordner / "fotos.weg")
        ablage.write_text("keine Ablage")
        with self.assertLogs("postbuch", "WARNING"):
            status, body, _ = self.call(
                "POST", f"/api/v1/entries/{entry['id']}/photos?id=spaeter", PNG, "image/png"
            )
        self.assertEqual(status, 503)
        self.assertEqual(len(self.store.get_entry(entry["id"]).photos), 0)


class S08Wiederholung(unittest.TestCase):
    """Verlorene Bestätigung: derselbe Vorgang kommt ein zweites Mal."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.tmp.name) / "p.sqlite3"),
                           clock=lambda: datetime(2026, 12, 3, 9, tzinfo=timezone.utc))
        self.entry = self.store.create_entry(
            Fields("incoming", sender="Otto Normal"), "postst", local_date=date(2026, 12, 3)
        )
        self.neu = Fields("incoming", sender="Otto Normal", description="berichtigt",
                          shipment_date=date(2026, 12, 3))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_wiederholte_berichtigung_ist_kein_konflikt(self):
        erste = self.store.update_entry(self.entry.id, self.neu, "postst", expected_version=1, reason="Tippfehler")
        zweite = self.store.update_entry(self.entry.id, self.neu, "postst", expected_version=1, reason="Tippfehler")
        self.assertEqual(erste.current.version, 2)
        self.assertEqual(zweite.current.version, 2)
        self.assertEqual(len(zweite.revisions), 2)

    def test_andere_person_bleibt_ein_konflikt(self):
        self.store.update_entry(self.entry.id, self.neu, "postst", expected_version=1, reason="x")
        with self.assertRaises(VersionConflict):
            self.store.update_entry(self.entry.id, self.neu, "leitung", expected_version=1, reason="x")

    def test_wiederholte_stornierung(self):
        self.store.cancel_entry(self.entry.id, "postst", expected_version=1, reason="Doppelt erfasst")
        wieder = self.store.cancel_entry(self.entry.id, "postst", expected_version=1, reason="Doppelt erfasst")
        self.assertEqual(wieder.current.version, 2)
        with self.assertRaises(ValidationError):
            self.store.cancel_entry(self.entry.id, "postst", expected_version=1, reason="Anderer Grund")


class S12Stornierung(Grundlage):
    """Begründungspflicht der Stornierung ließ sich umgehen (A06 Entwurf)."""

    def test_stornieren_ueber_berichtigung_braucht_begruendung(self):
        entry = self.eintrag()
        felder = {k: entry[k] for k in ("direction", "recipient", "postage_cents", "shipment_date")}
        status, _, _ = self.call(
            "PUT", f"/api/v1/entries/{entry['id']}", {**felder, "status": "cancelled", "expected_version": 1}
        )
        self.assertEqual(status, 422)

    def test_nicht_storniert_anlegen(self):
        status, _, _ = self.call("POST", "/api/v1/entries", {"direction": "incoming", "status": "cancelled"})
        self.assertEqual(status, 422)


class S09Verzeichnis(Grundlage):
    def test_bearbeiten_hebt_die_zusammenfuehrung_nicht_auf(self):
        self.store.save_contact(Contact(id="k-alt", organisation="Musterarchiv"), "leitung")
        self.store.save_contact(Contact(id="k-neu", organisation="Musterarchiv e. V."), "leitung")
        self.store.merge_contacts("k-alt", "k-neu", "leitung")
        self.call("POST", "/api/v1/contacts", {"id": "k-alt", "organisation": "Musterarchiv"})
        self.assertEqual(self.store.get_contact("k-alt").merged_into, "k-neu")


class S10Entwicklungsserver(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        wurzel = Path(self.tmp.name)
        (wurzel / "web").mkdir()
        (wurzel / "web" / "index.html").write_text("<!doctype html>")
        (wurzel / "web-alt").mkdir()
        (wurzel / "web-alt" / "geheim.txt").write_text("nicht ausliefern")
        self.app = StaticFiles(lambda e, s: [], wurzel / "web")

    def tearDown(self):
        self.tmp.cleanup()

    def abrufen(self, pfad):
        environ = {}
        setup_testing_defaults(environ)
        environ["PATH_INFO"] = pfad
        ergebnis = {}

        def start_response(status, headers):
            ergebnis["status"] = int(status.split()[0])
            ergebnis["kopf"] = dict(headers)

        rumpf = b"".join(self.app(environ, start_response))
        return ergebnis["status"], ergebnis["kopf"], rumpf

    def test_nachbarverzeichnis_mit_gleichem_anfang(self):
        status, _, rumpf = self.abrufen("/../web-alt/geheim.txt")
        self.assertEqual(status, 403)
        self.assertNotIn(b"nicht ausliefern", rumpf)

    def test_seiten_tragen_die_sicherheitsrichtlinie(self):
        status, kopf, _ = self.abrufen("/")
        self.assertEqual(status, 200)
        self.assertEqual(kopf["Content-Security-Policy"], CONTENT_SECURITY_POLICY)
        self.assertEqual(kopf["X-Frame-Options"], "DENY")
        # Mikrofon nur für die eigene Seite, für die Spracheingabe auf dem Gerät (E20).
        self.assertIn("microphone=(self)", kopf["Permissions-Policy"])
        self.assertIn("geolocation=()", kopf["Permissions-Policy"])

    def test_abgebrochene_verbindungen_halten_den_server_nicht_an(self):
        self.assertTrue(_Handler.timeout and _Handler.timeout <= 60)


class S11Kennungen(unittest.TestCase):
    def test_uuid_und_sprechende_kennungen(self):
        for gut in ("1d126ac2-aea3-44f7-9c5c-ac3930b0540c", "offline-1", "intern_erwerbung"):
            self.assertEqual(check_id(gut), gut)
        for schlecht in ("", ".", "..", "a/b", "a\\b", "-x", "a b", "ä", "x" * 65, None, 5):
            with self.assertRaises(ValidationError):
                check_id(schlecht)


if __name__ == "__main__":
    unittest.main()
