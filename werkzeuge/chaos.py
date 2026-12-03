"""Chaos-Lauf gegen den laufenden Server des Postbuchs.

Mehrere simulierte Erfassungsgeräte arbeiten gleichzeitig gegen einen echten
Serverprozess. Dazwischen streut der Lauf Störungen: fehlerhafte und
böswillige Eingaben, wiederholte und doppelt gesendete Warteschlangen,
abgebrochene Verbindungen, gleichzeitige Uploads derselben Kennung, eine
gesperrte Datenbank, eine ausgefallene Fotoablage und einen harten Absturz
des Servers mitten im Betrieb.

Geprüft wird nicht, ob einzelne Anfragen gelingen, sondern ob danach die
Zusagen des Postbuchs noch gelten:

* kein Serverfehler 500, kein Hängen, nach dem Absturz ein Neustart ohne Verlust
* jede bestätigte Erfassung ist da, genau einmal, mit unveränderter Historie
* Postbuchnummern eindeutig und lückenlos je Jahr und Richtung
* jedes Foto liegt mit passender Prüfsumme in der Fotoablage, nichts außerhalb
* der Export enthält keine Zellen, die Excel als Formel ausführt
* Lesende schreiben nichts, Schreibzugriffe ohne JSON werden nicht angenommen
* die Datenbank besteht ``PRAGMA integrity_check``

Alle Daten sind erfunden. Der Lauf arbeitet in einem eigenen temporären
Verzeichnis und berührt keine vorhandene Datenbank.

    python3 werkzeuge/chaos.py                       # ein Lauf, 25 Sekunden
    python3 werkzeuge/chaos.py --runden 10 --dauer 40  # die Schleife
    python3 werkzeuge/chaos.py --server intern       # ohne gunicorn

Der Rückgabewert ist 0 ohne Befund, sonst 1. Die Befunde stehen gruppiert am
Ende der Ausgabe, je Art mit einem Beispiel zum Nachstellen.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import http.client
import io
import json
import os
import random
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, urlencode

WURZEL = Path(__file__).resolve().parent.parent

# -- Erfundene Bausteine --------------------------------------------------

NAMEN = ["Erika Musterfrau", "Max Mustermann", "Lieschen Müller", "Otto Normal", "Jürgen Beispiel"]
ORGANISATIONEN = [
    "Beispielverlag GmbH",
    "Musterarchiv e. V.",
    "Institut für Erfundenes",
    "Probestelle Süd",
    "",
]
ANSCHRIFTEN = [
    "Musterweg 1\n07743 Jena",
    "Beispielstraße 12a\n99423 Weimar",
    "Postfach 10 20 30\n10115 Berlin",
    "Am Prüfstand 3\n04109 Leipzig",
]
# Zeichenketten, die in einer Tabellenkalkulation als Formel gelten würden.
FORMELN = ["=1+1", "+SUMME(A1:A3)", "-2+3", "@HEUTE()", '=HYPERLINK("http://example.invalid","x")']
SCHWIERIG = [
    "Ünïcødé – „Zitat“ · Gedankenstrich",
    "עברית mit Text",
    "😀 Sendung",
    "a" * 256,
    "Zeile\nmit\nUmbruch",
]
SENDUNGSARTEN = ["Brief", "Paket", "Einschreiben", "Kurier", "Päckchen", "Sonstige"]

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + os.urandom(48)
JPEG = b"\xff\xd8\xff\xe0" + os.urandom(60) + b"\xff\xd9"
PDF = b"%PDF-1.4\n" + b"1 0 obj\n<<>>\nendobj\n%%EOF\n"
HTML_ALS_BILD = b"<html><script>alert(document.domain)</script></html>"

ROLLEN = {
    "geraet-1": "erfassen",
    "geraet-2": "erfassen",
    "geraet-3": "erfassen",
    "geraet-4": "erfassen",
    "geraet-5": "erfassen",
    "geraet-6": "erfassen",
    "geraet-7": "erfassen",
    "geraet-8": "erfassen",
    "leserin": "lesen",
    "verwaltung": "verwalten",
}

# Zeichen, mit denen eine Zelle in Excel oder LibreOffice zur Formel wird.
FORMELANFANG = ("=", "+", "-", "@", "\t", "\r")


# -- Befunde --------------------------------------------------------------


@dataclass
class Befunde:
    eintraege: dict = field(default_factory=lambda: defaultdict(list))
    lock: threading.Lock = field(default_factory=threading.Lock)

    def melden(self, art: str, beispiel: str) -> None:
        with self.lock:
            liste = self.eintraege[art]
            if len(liste) < 3:
                liste.append(beispiel[:600])
            else:
                liste.append(None)

    def __bool__(self) -> bool:
        return bool(self.eintraege)

    def bericht(self) -> str:
        if not self.eintraege:
            return "Keine Befunde."
        zeilen = []
        for art, beispiele in sorted(self.eintraege.items()):
            zeilen.append(f"* {art} ({len(beispiele)}×)")
            for beispiel in [b for b in beispiele if b][:2]:
                zeilen.append(f"    {beispiel}")
        return "\n".join(zeilen)


# -- Server ---------------------------------------------------------------

_INTERN = """
import sys
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIServer, WSGIRequestHandler, make_server
from postbuch.api import create_app

class Server(ThreadingMixIn, WSGIServer):
    daemon_threads = True

class Leise(WSGIRequestHandler):
    timeout = 20
    def log_message(self, *a):
        pass

make_server("127.0.0.1", int(sys.argv[1]), create_app(), server_class=Server,
            handler_class=Leise).serve_forever()
"""


def _freier_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Serverprozess:
    """Startet die Anwendung so, wie sie im Betrieb läuft: eigener Prozess,
    ein Arbeiter mit mehreren Threads, Anmeldung über das Kopffeld."""

    def __init__(self, ordner: Path, art: str):
        self.ordner = ordner
        self.art = art
        self.port = _freier_port()
        self.prozess: subprocess.Popen | None = None
        rollen = ordner / "rollen.json"
        rollen.write_text(json.dumps(ROLLEN), encoding="utf-8")
        self.umgebung = {
            **os.environ,
            "POSTBUCH_DB": str(ordner / "postbuch.sqlite3"),
            "POSTBUCH_FOTOS": str(ordner / "fotos"),
            "POSTBUCH_ROLLEN": str(rollen),
            "POSTBUCH_STANDARDROLLE": "lesen",
            "PYTHONPATH": str(WURZEL),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        self.umgebung.pop("POSTBUCH_DEV_USER", None)
        self.protokoll = ordner / "server.log"

    def start(self) -> None:
        if self.art == "gunicorn":
            befehl = [
                sys.executable, "-m", "gunicorn", "--workers", "1", "--threads", "8",
                "--timeout", "60", "--graceful-timeout", "2",
                "--bind", f"127.0.0.1:{self.port}", "postbuch.api:create_app()",
            ]
        else:
            befehl = [sys.executable, "-c", _INTERN, str(self.port)]
        with open(self.protokoll, "ab") as handle:
            self.prozess = subprocess.Popen(
                befehl, cwd=self.ordner, env=self.umgebung, stdout=handle, stderr=handle,
                start_new_session=True,
            )
        frist = time.monotonic() + 20
        while time.monotonic() < frist:
            if self.prozess.poll() is not None:
                raise RuntimeError(f"Server beendet sich beim Start:\n{self.protokoll.read_text()[-2000:]}")
            try:
                status, _, _ = anfrage(self.port, "GET", "/api/v1/health", benutzer=None, zeit=2)
                if status == 200:
                    return
            except OSError:
                pass
            time.sleep(0.1)
        raise RuntimeError("Server antwortet nicht.")

    def absturz(self) -> None:
        """Harter Abbruch wie bei Stromausfall: kein Aufräumen, kein Abschluss."""
        if self.prozess and self.prozess.poll() is None:
            os.killpg(self.prozess.pid, signal.SIGKILL)
            self.prozess.wait(timeout=10)

    def stop(self) -> None:
        if self.prozess and self.prozess.poll() is None:
            os.killpg(self.prozess.pid, signal.SIGTERM)
            try:
                self.prozess.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.absturz()


# -- Zugriff --------------------------------------------------------------


def anfrage(port, methode, pfad, *, benutzer="geraet-1", koerper=None, inhalt="application/json",
            kopf=None, zeit=30):
    """Eine Anfrage, eine Verbindung. Liefert Status, Kopffelder und Rumpf."""
    verbindung = http.client.HTTPConnection("127.0.0.1", port, timeout=zeit)
    felder = {"Connection": "close", **(kopf or {})}
    if benutzer:
        felder["X-Remote-User"] = benutzer
    if koerper is not None:
        if not isinstance(koerper, (bytes, bytearray)):
            # Wie JSON.stringify im Browser: einzelne Ersatzzeichen als \\u-Folge.
            koerper = json.dumps(koerper).encode("utf-8")
        if inhalt is not None:
            felder["Content-Type"] = inhalt
    try:
        verbindung.request(methode, pfad, body=koerper, headers=felder)
        antwort = verbindung.getresponse()
        rumpf = antwort.read()
        return antwort.status, {k.lower(): v for k, v in antwort.getheaders()}, rumpf
    finally:
        verbindung.close()


def _json(rumpf: bytes):
    try:
        return json.loads(rumpf.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


# -- Geräte ---------------------------------------------------------------


@dataclass
class Bestaetigt:
    """Was der Server einem Gerät zugesagt hat. Der Maßstab nach dem Lauf."""

    stand: dict = field(default_factory=dict)  # Kennung -> {Fassung: Felder}
    fotos: dict = field(default_factory=dict)  # Foto-Kennung -> Prüfsumme
    lock: threading.Lock = field(default_factory=threading.Lock)

    def eintrag(self, daten: dict) -> None:
        felder = {k: daten.get(k) for k in FELDER}
        with self.lock:
            self.stand.setdefault(daten["id"], {})[daten["version"]] = felder

    def foto(self, kennung: str, inhalt: bytes) -> None:
        with self.lock:
            self.fotos[kennung] = hashlib.sha256(inhalt).hexdigest()


FELDER = (
    "direction", "sender", "recipient", "description", "shipment_type", "shipment_date",
    "postage_cents", "psp_element", "status", "note",
)


class Geraet(threading.Thread):
    """Ein Erfassungsgerät mit eigener Warteschlange und eigenem Gedächtnis."""

    def __init__(self, nummer, lauf: "Lauf"):
        super().__init__(daemon=True, name=f"geraet-{nummer}")
        self.benutzer = f"geraet-{nummer}"
        self.lauf = lauf
        self.zufall = random.Random(lauf.seed * 1000 + nummer)
        self.bekannt: dict[str, int] = {}  # Kennung -> zuletzt gesehene Fassung
        self.gesendet: list[dict] = []  # bereits übertragene Vorgänge, zum Wiederholen

    # Erzeugung erfundener Sendungen

    def _text(self, auswahl):
        z = self.zufall.random()
        if z < 0.08:
            return self.zufall.choice(FORMELN)
        if z < 0.15:
            return self.zufall.choice(SCHWIERIG)
        return self.zufall.choice(auswahl)

    def felder(self) -> dict:
        richtung = self.zufall.choice(["incoming", "outgoing"])
        daten = {
            "direction": richtung,
            "sender": {"name": self._text(NAMEN), "organisation": self._text(ORGANISATIONEN),
                       "address": self.zufall.choice(ANSCHRIFTEN)},
            "recipient": {"name": self._text(NAMEN), "organisation": self._text(ORGANISATIONEN),
                          "address": self.zufall.choice(ANSCHRIFTEN)},
            "description": self._text(["Rechnung", "Fernleihe", "Inhalt unbekannt", "Bücher"]),
            "shipment_type": self.zufall.choice(SENDUNGSARTEN),
            "shipment_date": f"{self.zufall.choice([2025, 2026, 2026, 2026])}-"
                             f"{self.zufall.randint(1, 12):02d}-{self.zufall.randint(1, 28):02d}",
        }
        if richtung == "outgoing":
            daten["postage_cents"] = self.zufall.choice([None, 0, 85, 180, 495, 1999])
            daten["psp_element"] = self.zufall.choice([None, "0.0123.45-6", "FSU-0815", "=1+2"])
        return daten

    def gift(self) -> dict:
        """Ein Vorgang, der abgewiesen werden muss – aber nie den Server stürzen darf."""
        art = self.zufall.randrange(16)
        gut = self.felder()
        if art == 0:
            return {"op": "create", "id": {"nicht": "text"}, "data": gut}
        if art == 1:
            return {"op": "create", "id": ["liste"], "data": gut}
        if art == 2:
            return {"op": "create", "id": "../" * 5 + "ausbruch", "data": gut}
        if art == 3:
            return {"op": "create", "id": "x" * 5000, "data": gut}
        if art == 4:
            return {"op": "create", "id": str(uuid.uuid4()), "data": {**gut, "sender": ["liste"]}}
        if art == 5:
            return {"op": "create", "id": str(uuid.uuid4()), "data": {**gut, "description": "\ud800"}}
        if art == 6:
            return {"op": "create", "id": str(uuid.uuid4()), "data": {**gut, "postage_cents": 1.5}}
        if art == 7:
            return {"op": "update", "id": 12345, "expected_version": 1, "data": gut}
        if art == 8:
            return {"op": "update", "id": str(uuid.uuid4()), "expected_version": "1", "data": gut}
        if art == 9:
            return {"op": "cancel", "id": {"a": 1}, "expected_version": [1], "reason": "x"}
        if art == 10:
            return {"op": "loeschen", "id": str(uuid.uuid4())}
        if art == 11:
            return "kein Objekt"
        if art == 12:
            return {"op": "create", "id": str(uuid.uuid4()), "data": "abc"}
        if art == 13:
            return {"op": "create", "id": str(uuid.uuid4()), "data": {**gut, "shipment_date": "2026-02-30"}}
        if art == 14:
            return {"op": "cancel", "id": str(uuid.uuid4()), "expected_version": "eins", "reason": "x"}
        return {"op": "create", "id": str(uuid.uuid4()), "data": {**gut, "direction": "seitwärts"}}

    # Aufruf mit Buchführung

    def rufe(self, methode, pfad, **kw):
        beginn = time.monotonic()
        try:
            status, kopf, rumpf = anfrage(self.lauf.server.port, methode, pfad, benutzer=self.benutzer, **kw)
        except (OSError, http.client.HTTPException) as fehler:
            if not self.lauf.stoerung_aktiv(beginn):
                self.lauf.befunde.melden(
                    "Verbindung bricht ab oder hängt", f"{methode} {pfad}: {fehler!r}"
                )
            return None, {}, b""
        self.lauf.statistik[status] += 1
        if status >= 500 and not (status == 503 and self.lauf.stoerung_aktiv(beginn)):
            self.lauf.befunde.melden(
                f"Serverfehler {status}", f"{methode} {pfad} → {rumpf[:200]!r}"
            )
        return status, kopf, rumpf

    def merke(self, daten) -> None:
        if isinstance(daten, dict) and "id" in daten and "version" in daten:
            self.bekannt[daten["id"]] = daten["version"]
            self.lauf.bestaetigt.eintrag(daten)

    # Handlungen

    def erfassen(self):
        kennung = str(uuid.uuid4())
        status, _, rumpf = self.rufe("POST", "/api/v1/entries", koerper={"id": kennung, **self.felder()})
        if status == 201:
            self.merke(_json(rumpf))
            self.gesendet.append({"op": "create", "id": kennung, "data": self.felder()})

    def synchronisieren(self):
        vorgaenge = []
        for _ in range(self.zufall.randint(1, 12)):
            z = self.zufall.random()
            if z < 0.35:
                kennung = str(uuid.uuid4())
                vorgaenge.append({"op": "create", "id": kennung, "client_ref": kennung,
                                  "data": {**self.felder(), "local_date": "2026-12-03"}})
            elif z < 0.5 and self.bekannt:
                kennung = self.zufall.choice(list(self.bekannt))
                vorgaenge.append({"op": "update", "id": kennung, "client_ref": f"u-{kennung}",
                                  "expected_version": self.bekannt[kennung], "data": self.felder(),
                                  "reason": "Chaos"})
            elif z < 0.6 and self.gesendet:
                # Wiederholte Übertragung eines bereits gesendeten Vorgangs.
                vorgaenge.append(self.zufall.choice(self.gesendet))
            elif z < 0.75:
                vorgaenge.append(self.gift())
            elif self.bekannt:
                kennung = self.zufall.choice(list(self.bekannt))
                vorgaenge.append({"op": "cancel", "id": kennung, "client_ref": f"c-{kennung}",
                                  "expected_version": self.bekannt[kennung], "reason": "Chaos-Storno"})
        # Doppelt gesendet: zwei Übertragungen derselben Warteschlange gleichzeitig.
        doppelt = self.zufall.random() < 0.2
        ergebnisse = []

        def senden():
            status, _, rumpf = self.rufe("POST", "/api/v1/sync", koerper={"operations": vorgaenge})
            if status == 200:
                ergebnisse.append(_json(rumpf))

        if doppelt:
            faeden = [threading.Thread(target=senden) for _ in range(2)]
            for faden in faeden:
                faden.start()
            for faden in faeden:
                faden.join()
        else:
            senden()
        for antwort in ergebnisse:
            for ergebnis in (antwort or {}).get("results", []):
                if ergebnis.get("status") == "ok":
                    self.merke(ergebnis.get("entry"))
                elif ergebnis.get("status") == "retry":
                    self.lauf.zurueckgestellt += 1
        self.gesendet.extend(v for v in vorgaenge if isinstance(v, dict) and v.get("op") == "create")

    def berichtigen(self):
        if not self.bekannt:
            return
        kennung = self.zufall.choice(list(self.bekannt))
        veraltet = self.zufall.random() < 0.3
        version = self.bekannt[kennung] - (1 if veraltet and self.bekannt[kennung] > 1 else 0)
        koerper = {**self.felder(), "expected_version": version, "reason": "Berichtigung im Chaos"}
        status, _, rumpf = self.rufe("PUT", f"/api/v1/entries/{kennung}", koerper=koerper)
        if status == 200:
            daten = _json(rumpf)
            self.merke(daten)
            if self.zufall.random() < 0.25:
                # Verlorene Bestätigung: das Gerät sendet denselben Vorgang noch einmal.
                wieder, _, rumpf = self.rufe("PUT", f"/api/v1/entries/{kennung}", koerper=koerper)
                if wieder == 409:
                    zweite = _json(rumpf)
                    # Nur ein Fehler, wenn niemand dazwischen geändert hat.
                    aktuell = self.rufe("GET", f"/api/v1/entries/{kennung}")
                    if aktuell[0] == 200 and (_json(aktuell[2]) or {}).get("version") == daten["version"]:
                        self.lauf.befunde.melden(
                            "Wiederholte Berichtigung meldet Konflikt mit sich selbst",
                            f"PUT {kennung} Fassung {version}: {zweite}",
                        )
        elif status == 409:
            status, _, rumpf = self.rufe("GET", f"/api/v1/entries/{kennung}")
            if status == 200:
                self.merke(_json(rumpf))

    def foto(self):
        if not self.bekannt:
            return
        kennung = self.zufall.choice(list(self.bekannt))
        z = self.zufall.random()
        inhalt, art = self.zufall.choice([(PNG, "image/png"), (JPEG, "image/jpeg"), (PDF, "application/pdf")])
        foto_id = str(uuid.uuid4())
        if z < 0.15:
            # Böswillige Kennungen: Pfadausbruch, Überschreiben eines fremden Fotos.
            vorhandene = list(self.lauf.bestaetigt.fotos)
            foto_id = self.zufall.choice(
                ["../../ausbruch", "/tmp/chaos-ausbruch", "unter/ordner",
                 "./" + (self.zufall.choice(vorhandene) if vorhandene else "x"),
                 "a\r\nX-Eingeschleust: 1", "..", "."]
            )
        elif z < 0.25:
            inhalt, art = HTML_ALS_BILD, "image/png"  # falsch beschriftet
        elif z < 0.3:
            art = "text/html"
        pfad = f"/api/v1/entries/{kennung}/photos?" + urlencode({"id": foto_id, "filename": "beleg.png"})
        gleichzeitig = z > 0.85
        antworten = []

        def hochladen():
            antworten.append(self.rufe("POST", pfad, koerper=inhalt, inhalt=art))

        faeden = [threading.Thread(target=hochladen) for _ in range(3 if gleichzeitig else 1)]
        for faden in faeden:
            faden.start()
        for faden in faeden:
            faden.join()
        for status, _, rumpf in antworten:
            if status == 201:
                daten = _json(rumpf) or {}
                if inhalt is HTML_ALS_BILD:
                    self.lauf.befunde.melden(
                        "Datei mit falschem Inhalt als Foto angenommen", f"{art}: {inhalt[:40]!r}"
                    )
                if daten.get("id"):
                    self.lauf.bestaetigt.foto(daten["id"], inhalt)
                    abruf, kopf, bild = self.rufe("GET", f"/api/v1/photos/{quote(daten['id'], safe='')}")
                    if abruf == 200 and hashlib.sha256(bild).hexdigest() != hashlib.sha256(inhalt).hexdigest():
                        # Gleichzeitige Uploads derselben Kennung dürfen das Foto nicht verändern,
                        # wohl aber verschiedene Inhalte zurückweisen.
                        if not gleichzeitig:
                            self.lauf.befunde.melden("Foto weicht vom Hochgeladenen ab", pfad)

    def suchen(self):
        werte = [
            {"query": self.zufall.choice(["Muster", "jena 2026", "ä ö ü", "%", "_", "' OR 1=1 --"])},
            {"limit": self.zufall.choice(["5", "-1", "0", "99999999999999999999", "abc"])},
            {"offset": self.zufall.choice(["0", "-5", "99999999999999999999999"])},
            {"date_from": self.zufall.choice(["2026-01-01", "gestern", "2026-13-01"])},
            {"direction": self.zufall.choice(["incoming", "outgoing", "quer"])},
            {"query": " ".join(["wort"] * self.zufall.choice([1, 50, 400]))},
            {"contact_id": "\x00"},
        ]
        parameter = self.zufall.choice(werte)
        self.rufe("GET", "/api/v1/entries?" + urlencode(parameter))
        if self.zufall.random() < 0.3:
            self.rufe("GET", "/api/v1/summary/postage?" + urlencode(self.zufall.choice(werte)))

    def kontakt(self):
        z = self.zufall.random()
        nutzlast = {"name": self._text(NAMEN), "organisation": self._text(ORGANISATIONEN),
                    "address": self.zufall.choice(ANSCHRIFTEN)}
        if z < 0.2:
            nutzlast["aliases"] = self.zufall.choice([5, {"a": 1}, "abc", [1, 2], None])
        elif z < 0.3:
            nutzlast["id"] = self.zufall.choice([{"a": 1}, "../x", "y" * 3000])
        elif z < 0.35:
            nutzlast["internal"] = "ja"
        self.rufe("POST", "/api/v1/contacts", koerper=nutzlast)
        if self.zufall.random() < 0.3:
            self.rufe("GET", "/api/v1/contacts/suggest?" + urlencode({"text": self._text(NAMEN)}))

    def roh(self):
        """Missbrauch auf Ebene der Verbindung."""
        port = self.lauf.server.port
        art = self.zufall.randrange(9)
        if art <= 2:
            # Abgebrochener Upload: angekündigte Länge, aber nur ein Bruchteil gesendet.
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
                    s.sendall(
                        b"POST /api/v1/sync HTTP/1.1\r\nHost: x\r\nX-Remote-User: " + self.benutzer.encode()
                        + b"\r\nContent-Type: application/json\r\nContent-Length: 5000\r\n\r\n{\"operations\": ["
                    )
            except OSError:
                pass
            return
        if art == 3:
            koerper = b"[" * 200_000 + b"]" * 200_000  # tief verschachtelt
        elif art == 4:
            koerper = b'{"operations": [{"op": "create", "data": {"postage_cents": ' + b"9" * 6000 + b"}}]}"
        elif art == 5:
            koerper = b"\xff\xfe\x00kein utf-8"
        elif art == 6:
            koerper = b"{" * 10
        elif art == 7:
            self.rufe("POST", "/api/v1/sync", koerper=b"x", kopf={"Content-Length": "-1"}, inhalt=None)
            return
        else:
            koerper = json.dumps({"operations": [self.felder()] * 201}).encode()
        self.rufe("POST", "/api/v1/sync", koerper=koerper)

    def fremdbestimmt(self):
        """Schreibzugriffe, die ein Browser auch von einer fremden Seite aus absetzen könnte."""
        nutzlast = json.dumps({"id": str(uuid.uuid4()), **self.felder()}).encode()
        status, _, rumpf = self.rufe(
            "POST", "/api/v1/entries", koerper=nutzlast, inhalt="text/plain",
            kopf={"Origin": "https://fremd.example", "Sec-Fetch-Site": "cross-site"},
        )
        if status == 201:
            self.lauf.befunde.melden(
                "Schreibzugriff von fremder Seite angenommen (CSRF)",
                "POST /api/v1/entries mit text/plain und Sec-Fetch-Site: cross-site",
            )
            self.merke(_json(rumpf))

    def leserin(self):
        status, _, _ = anfrage(
            self.lauf.server.port, "POST", "/api/v1/entries", benutzer="leserin",
            koerper={"id": str(uuid.uuid4()), **self.felder()},
        )
        if status == 201:
            self.lauf.befunde.melden("Rolle lesen konnte schreiben", "POST /api/v1/entries als leserin")

    def run(self):
        handlungen = [
            (self.erfassen, 18), (self.synchronisieren, 18), (self.berichtigen, 10),
            (self.foto, 10), (self.suchen, 10), (self.kontakt, 6), (self.roh, 6),
            (self.fremdbestimmt, 2), (self.leserin, 2),
        ]
        auswahl, gewichte = zip(*handlungen)
        while time.monotonic() < self.lauf.ende:
            if self.lauf.pause.is_set():
                time.sleep(0.05)
                continue
            try:
                self.zufall.choices(auswahl, gewichte)[0]()
            except Exception as fehler:  # Fehler im Prüfgerät selbst sichtbar machen
                self.lauf.befunde.melden("Fehler im Chaos-Werkzeug", repr(fehler))


# -- Lauf -----------------------------------------------------------------


class Lauf:
    def __init__(self, seed: int, dauer: float, geraete: int, server_art: str, absturz: bool):
        self.seed = seed
        self.dauer = dauer
        self.anzahl = geraete
        self.server_art = server_art
        self.mit_absturz = absturz
        self.befunde = Befunde()
        self.bestaetigt = Bestaetigt()
        self.statistik = defaultdict(int)
        # Vorgänge, die der Server in einer Übertragung wegen einer Sperre
        # zurückgestellt hat. Dort antwortet er mit 200 und „retry“ je Vorgang,
        # nicht mit 503. Ohne diese Zählung sah ein Lauf, dessen Geräte
        # während der Sperre gerade übertrugen, so aus, als hätte die Sperre
        # nicht gegriffen.
        self.zurueckgestellt = 0
        self.pause = threading.Event()
        self._stoerungen_zeit: list[list] = []
        self.zufall = random.Random(seed)

    def stoerung_aktiv(self, seit: float | None = None) -> bool:
        """War während der Anfrage (ab ``seit``) eine Störung im Gang?

        Eine Anfrage, die kurz vor dem Ende einer Datenbanksperre begann, wartet
        bis zu zehn Sekunden und meldet danach zu Recht 503. Maßgeblich ist
        deshalb die Überschneidung mit dem Störungszeitraum, nicht der Augenblick
        der Antwort.
        """
        seit = time.monotonic() if seit is None else seit
        return any(ende is None or ende >= seit for _, ende in self._stoerungen_zeit)

    @contextlib.contextmanager
    def _stoerung(self):
        zeitraum = [time.monotonic(), None]
        self._stoerungen_zeit.append(zeitraum)
        try:
            yield
        finally:
            zeitraum[1] = time.monotonic()

    def ausfuehren(self) -> Befunde:
        with tempfile.TemporaryDirectory(prefix="postbuch-chaos-") as tmp:
            self.ordner = Path(tmp)
            self.server = Serverprozess(self.ordner, self.server_art)
            self.server.start()
            self.ende = time.monotonic() + self.dauer
            geraete = [Geraet(n + 1, self) for n in range(self.anzahl)]
            for geraet in geraete:
                geraet.start()
            try:
                self._stoerungen()
            finally:
                for geraet in geraete:
                    geraet.join(timeout=60)
                self.server.stop()
                self._pruefen()
            self.server.stop()
        return self.befunde

    # Störungen der Umgebung, nacheinander im Hauptfaden

    def _stoerungen(self):
        plan = ["sperre", "fotoablage"] + (["absturz"] if self.mit_absturz else [])
        self.zufall.shuffle(plan)
        abstand = self.dauer / (len(plan) + 1)
        for stoerung in plan:
            time.sleep(max(0.0, min(abstand, self.ende - time.monotonic() - 1)))
            if time.monotonic() >= self.ende:
                break
            getattr(self, f"_{stoerung}")()
        while time.monotonic() < self.ende:
            time.sleep(0.2)

    def _sperre(self):
        """Ein Sicherungslauf oder ein Wartungswerkzeug hält die Datenbank fest."""
        with self._stoerung():
            verbindung = sqlite3.connect(self.ordner / "postbuch.sqlite3", timeout=30, isolation_level=None)
            try:
                verbindung.execute("BEGIN EXCLUSIVE")
                time.sleep(12)
                verbindung.execute("COMMIT")
            finally:
                verbindung.close()
        self._lebt("nach Datenbanksperre")

    def _fotoablage(self):
        """Die Fotoablage fällt aus (Netzlaufwerk weg, Platte voll)."""
        fotos = self.ordner / "fotos"
        beiseite = self.ordner / "fotos.beiseite"
        with self._stoerung():
            try:
                fotos.rename(beiseite)
                fotos.write_text("keine Ablage")  # Schreiben in „fotos/…“ schlägt fehl
                time.sleep(6)
            finally:
                fotos.unlink(missing_ok=True)
                beiseite.rename(fotos)
        self._lebt("nach Ausfall der Fotoablage")

    def _absturz(self):
        """Harter Absturz mitten im Betrieb, danach Neustart auf denselben Daten."""
        with self._stoerung():
            self.pause.set()
            try:
                time.sleep(0.3)
                self.server.absturz()
                self.server.start()
            finally:
                self.pause.clear()
        self._lebt("nach Absturz und Neustart")

    def _lebt(self, anlass):
        try:
            status, _, _ = anfrage(self.server.port, "GET", "/api/v1/session", zeit=10)
            if status != 200:
                self.befunde.melden("Server erholt sich nicht", f"{anlass}: Status {status}")
        except OSError as fehler:
            self.befunde.melden("Server erholt sich nicht", f"{anlass}: {fehler!r}")

    # Invarianten nach dem Lauf

    def _pruefen(self):
        datei = self.ordner / "postbuch.sqlite3"
        db = sqlite3.connect(f"file:{datei}?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        b = self.befunde

        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            b.melden("Datenbank beschädigt", "PRAGMA integrity_check")
        if db.execute("PRAGMA foreign_key_check").fetchall():
            b.melden("Verweise ins Leere", "PRAGMA foreign_key_check")

        eintraege = {r["id"]: r for r in db.execute("SELECT * FROM entries")}
        fassungen = defaultdict(dict)
        for r in db.execute("SELECT * FROM revisions"):
            fassungen[r["entry_id"]][r["version"]] = r
        for kennung, zeile in eintraege.items():
            vorhanden = sorted(fassungen[kennung])
            if vorhanden != list(range(1, zeile["current_version"] + 1)):
                b.melden("Historie lückenhaft", f"{kennung}: {vorhanden} bei Fassung {zeile['current_version']}")
            if not isinstance(kennung, str) or len(kennung) > 64 or "/" in kennung or ".." in kennung:
                b.melden("Kennung ungeprüft gespeichert", repr(kennung)[:120])

        # Bestätigtes ist da, und frühere Fassungen sind unverändert.
        for kennung, staende in self.bestaetigt.stand.items():
            if kennung not in eintraege:
                b.melden("Bestätigte Erfassung verloren", kennung)
                continue
            for version, felder in staende.items():
                zeile = fassungen[kennung].get(version)
                if zeile is None:
                    b.melden("Bestätigte Fassung verloren", f"{kennung} Fassung {version}")
                    continue
                gespeichert = json.loads(zeile["fields_json"])
                if any(gespeichert.get(k) != felder.get(k) for k in FELDER):
                    b.melden("Frühere Fassung verändert", f"{kennung} Fassung {version}")

        # Postbuchnummern: eindeutig, lückenlos je Jahr und Richtung.
        nummern = defaultdict(list)
        for zeile in eintraege.values():
            if zeile["number"]:
                jahr, richtung, lfd = zeile["number"].split("-")
                nummern[(jahr, richtung)].append(int(lfd))
            else:
                b.melden("Eintrag ohne Postbuchnummer", zeile["id"])
        for schluessel, liste in nummern.items():
            if sorted(liste) != list(range(1, len(liste) + 1)):
                fehlend = sorted(set(range(1, max(liste) + 1)) - set(liste))[:5]
                b.melden("Postbuchnummern mit Lücken oder doppelt", f"{schluessel}: fehlend {fehlend}")

        # Fotos: jede Zeile hat ihre Datei mit passender Prüfsumme, nichts liegt außerhalb.
        ablage = (self.ordner / "fotos").resolve()
        for zeile in db.execute("SELECT * FROM photos"):
            treffer = [
                ziel for ziel in (ablage / f"{zeile['id']}{e}" for e in (".jpg", ".png", ".webp", ".pdf"))
                if ziel.is_file()
            ]
            if treffer and treffer[0].resolve().parent != ablage:
                b.melden("Foto liegt außerhalb der Fotoablage", repr(zeile["id"])[:120])
            if not treffer:
                b.melden("Foto ohne Datei", repr(zeile["id"])[:120])
            elif hashlib.sha256(treffer[0].read_bytes()).hexdigest() != zeile["sha256"]:
                b.melden("Fotodatei passt nicht zur Prüfsumme", repr(zeile["id"])[:120])
        for kennung, pruefsumme in self.bestaetigt.fotos.items():
            zeile = db.execute("SELECT sha256 FROM photos WHERE id = ?", (kennung,)).fetchone()
            if zeile is None:
                b.melden("Bestätigtes Foto verloren", kennung)
            elif zeile["sha256"] != pruefsumme:
                b.melden("Foto nachträglich überschrieben", kennung)
        erwartet = {"postbuch.sqlite3", "postbuch.sqlite3-wal", "postbuch.sqlite3-shm", "fotos",
                    "rollen.json", "server.log"}
        for pfad in self.ordner.iterdir():
            if pfad.name not in erwartet:
                b.melden("Datei außerhalb der Fotoablage geschrieben", pfad.name)
        if ablage.is_dir():
            for pfad in ablage.rglob("*"):
                if pfad.is_dir() or pfad.parent != ablage:
                    b.melden("Unterordner in der Fotoablage angelegt", str(pfad.relative_to(ablage)))
        for fremd in [*Path("/tmp").glob("chaos-ausbruch*"), *self.ordner.parent.glob("ausbruch*")]:
            b.melden("Datei außerhalb der Fotoablage geschrieben", str(fremd))
            fremd.unlink(missing_ok=True)
        db.close()

        # Export: keine Zelle darf als Formel starten. Prüfung über den Server.
        try:
            self.server.start() if self.server.prozess.poll() is not None else None
            status, _, rumpf = anfrage(self.server.port, "GET", "/api/v1/export.csv?limit=1000", zeit=60)
            if status == 200:
                text = rumpf.decode("utf-8-sig")
                for zeile in csv.reader(io.StringIO(text), delimiter=";"):
                    for zelle in zeile:
                        if zelle.startswith(FORMELANFANG):
                            b.melden("Export enthält Formeln (CSV-Injektion)", zelle[:60])
                            break
            else:
                b.melden("Export schlägt fehl", f"Status {status}")
            status, kopf, _ = anfrage(self.server.port, "GET", "/", zeit=10)
            status, kopf, _ = anfrage(self.server.port, "GET", "/api/v1/session", zeit=10)
            for name in ("content-security-policy", "x-frame-options", "referrer-policy"):
                if name not in kopf:
                    b.melden("Sicherheitskopffeld fehlt in der Schnittstelle", name)
        except OSError as fehler:
            b.melden("Server nach dem Lauf nicht erreichbar", repr(fehler))

        protokoll = self.server.protokoll.read_text(errors="replace") if self.server.protokoll.exists() else ""
        if os.environ.get("CHAOS_PROTOKOLL"):
            Path(os.environ["CHAOS_PROTOKOLL"]).write_text(protokoll)
        if "Traceback" in protokoll:
            ausschnitt = protokoll[protokoll.index("Traceback"):][:500]
            b.melden("Unbehandelte Ausnahme im Serverprotokoll", ausschnitt.replace("\n", " ⏎ "))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--runden", type=int, default=1, help="Anzahl der Läufe in der Schleife")
    parser.add_argument("--dauer", type=float, default=25, help="Sekunden je Lauf")
    parser.add_argument("--geraete", type=int, default=6)
    parser.add_argument("--seed", type=int, default=int(time.time()) % 100000)
    parser.add_argument("--server", choices=["gunicorn", "intern"], default=None)
    parser.add_argument("--ohne-absturz", action="store_true")
    args = parser.parse_args(argv)

    art = args.server
    if art is None:
        try:
            import gunicorn  # noqa: F401

            art = "gunicorn"
        except ImportError:
            art = "intern"

    gesamt = 0
    for runde in range(args.runden):
        seed = args.seed + runde
        lauf = Lauf(seed, args.dauer, args.geraete, art, absturz=not args.ohne_absturz)
        befunde = lauf.ausfuehren()
        antworten = ", ".join(f"{k}: {v}" for k, v in sorted(lauf.statistik.items()))
        print(f"Runde {runde + 1}/{args.runden} · Seed {seed} · Server {art} · "
              f"{len(lauf.bestaetigt.stand)} bestätigte Einträge · Antworten {antworten} · "
              f"zurückgestellte Vorgänge {lauf.zurueckgestellt}")
        print(befunde.bericht())
        print()
        gesamt += len(befunde.eintraege)
    return 1 if gesamt else 0


if __name__ == "__main__":
    raise SystemExit(main())
