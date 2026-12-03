"""Dauerhafte Speicherung in SQLite.

Entwurfsentscheidungen:

* Revisionen sind fortschreibend. Datenbankauslöser weisen jedes ``UPDATE`` und
  ``DELETE`` auf der Revisionstabelle zurück. Eine Korrektur schreibt eine neue
  Zeile; der frühere Stand bleibt lesbar.
* Die Kennung einer Sendung vergibt das Erfassungsgerät, auch ohne Netz. Eine
  wiederholte Übertragung derselben Kennung legt keinen zweiten Eintrag an.
* Die lesbare Postbuchnummer vergibt ausschließlich der Server, fortlaufend je
  Jahr und Richtung.
* Fotos liegen als Dateien neben der Datenbank, nicht in ihr. Die Datenbank hält
  Metadaten und Prüfsumme.

SQLite trägt einen Pilotbetrieb einer Poststelle ohne Weiteres. Der Wechsel auf
PostgreSQL berührt nur dieses Modul; das Schema ist bewusst schlicht gehalten.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

from .domain import (
    Contact,
    Entry,
    Fields,
    NotFound,
    Photo,
    Revision,
    ValidationError,
    VersionConflict,
    check_id,
    clean_text,
    new_id,
    normalise,
    postbuch_number,
)

__all__ = ["Store", "SCHEMA_VERSION", "StorageUnavailable", "IntegrityProblem", "is_transient"]


class StorageUnavailable(RuntimeError):
    """Datenbank oder Fotoablage sind vorübergehend nicht nutzbar.

    Kein Fehler der Eingabe: derselbe Vorgang gelingt später. Die Schnittstelle
    meldet das als 503, die Web-App behält den Vorgang in der Warteschlange.
    """


class IntegrityProblem(RuntimeError):
    """Eine gespeicherte Datei stimmt nicht mehr mit ihrer Prüfsumme überein."""

SCHEMA_VERSION = 1

_SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entries (
    id              TEXT PRIMARY KEY,
    number          TEXT UNIQUE,
    created_at      TEXT NOT NULL,
    current_version INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS revisions (
    entry_id             TEXT    NOT NULL REFERENCES entries(id),
    version              INTEGER NOT NULL,
    recorded_at          TEXT    NOT NULL,
    actor                TEXT    NOT NULL,
    reason               TEXT    NOT NULL DEFAULT '',
    fields_json          TEXT    NOT NULL,
    direction            TEXT    NOT NULL,
    shipment_date        TEXT,
    shipment_type        TEXT    NOT NULL,
    status               TEXT    NOT NULL,
    postage_cents        INTEGER,
    psp_element          TEXT,
    sender_contact_id    TEXT,
    recipient_contact_id TEXT,
    search_text          TEXT    NOT NULL,
    PRIMARY KEY (entry_id, version)
);

CREATE TRIGGER IF NOT EXISTS revisions_are_append_only_update
BEFORE UPDATE ON revisions
BEGIN
    SELECT RAISE(ABORT, 'Revisionen duerfen nicht veraendert werden.');
END;

CREATE TRIGGER IF NOT EXISTS revisions_are_append_only_delete
BEFORE DELETE ON revisions
BEGIN
    SELECT RAISE(ABORT, 'Revisionen duerfen nicht geloescht werden.');
END;

CREATE TABLE IF NOT EXISTS counters (
    direction TEXT    NOT NULL,
    year      INTEGER NOT NULL,
    used      INTEGER NOT NULL,
    PRIMARY KEY (direction, year)
);

CREATE TABLE IF NOT EXISTS contacts (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL DEFAULT '',
    organisation TEXT NOT NULL DEFAULT '',
    address      TEXT NOT NULL DEFAULT '',
    aliases_json TEXT NOT NULL DEFAULT '[]',
    internal     INTEGER NOT NULL DEFAULT 0,
    psp_element  TEXT,
    merged_into  TEXT REFERENCES contacts(id),
    search_text  TEXT NOT NULL DEFAULT '',
    updated_at   TEXT NOT NULL,
    updated_by   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS photos (
    id          TEXT PRIMARY KEY,
    entry_id    TEXT NOT NULL REFERENCES entries(id),
    filename    TEXT NOT NULL,
    media_type  TEXT NOT NULL,
    byte_size   INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    caption     TEXT NOT NULL DEFAULT '',
    added_by    TEXT NOT NULL,
    added_at    TEXT NOT NULL,
    removed_by  TEXT,
    removed_at  TEXT
);

CREATE INDEX IF NOT EXISTS revisions_current
    ON revisions (entry_id, version DESC);
CREATE INDEX IF NOT EXISTS revisions_by_date
    ON revisions (shipment_date DESC);
CREATE INDEX IF NOT EXISTS photos_by_entry
    ON photos (entry_id);
CREATE INDEX IF NOT EXISTS contacts_by_search
    ON contacts (search_text);
"""

_ALLOWED_MEDIA = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
}

MAX_PHOTO_BYTES = 12 * 1024 * 1024

# Höchstens so viele Suchwörter je Anfrage. Jedes Wort ist eine LIKE-Bedingung
# über alle Fassungen; vierhundert davon banden den Server sekundenlang.
MAX_SEARCH_WORDS = 20
MAX_OFFSET = 1_000_000

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _signature_ok(media_type: str, data: bytes) -> bool:
    """Prüft, ob der Inhalt zur angegebenen Dateiart passt.

    Anlass: Angenommen wurde bisher, was der Client als Bild bezeichnete, auch
    eine HTML-Seite. Ausgeliefert wird das Foto vom Ursprung der Anwendung; eine
    als Bild getarnte Seite darf dort nicht liegen.
    """
    if media_type == "image/jpeg":
        return data[:3] == b"\xff\xd8\xff"
    if media_type == "image/png":
        return data[:8] == b"\x89PNG\r\n\x1a\n"
    if media_type == "image/webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if media_type == "application/pdf":
        return b"%PDF-" in data[:1024]
    return False


def _plain_line(value: object, limit: int) -> str:
    """Dateiname und Bildunterschrift: Steuerzeichen fallen weg, statt abzuweisen.

    Ein Foto soll nicht an einem seltsamen Dateinamen des Geräts scheitern.
    """
    if not isinstance(value, str):
        return ""
    text = _CONTROL.sub(" ", value)
    text = "".join(c for c in text if not 0xD800 <= ord(c) <= 0xDFFF)
    return " ".join(text.split())[:limit]


def is_transient(exc: sqlite3.OperationalError) -> bool:
    """Gesperrt oder belegt: gelingt beim nächsten Versuch. Alles andere nicht."""
    text = str(exc).lower()
    return "locked" in text or "busy" in text

def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _from_iso(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


class Store:
    """Zugriff auf Postbuchdaten. Nicht thread-übergreifend geteilt verwenden."""

    def __init__(self, path: str | Path = ":memory:", *, photo_dir: str | Path | None = None, clock=None):
        self.path = str(path)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        # Eine Verbindung je Thread: SQLite-Verbindungen sind nicht
        # threadübergreifend verwendbar, ein WSGI-Server bedient Anfragen aber
        # aus wechselnden Threads. Bei ``:memory:`` teilen sich alle Threads
        # dieselbe Datenbank über einen benannten gemeinsamen Zwischenspeicher.
        self._shared_memory = self.path == ":memory:"
        if self._shared_memory:
            self._dsn = f"file:postbuch-{id(self):x}?mode=memory&cache=shared"
            self._keepalive = self._connect()
        else:
            self._dsn = self.path
            self._keepalive = None
        self._local = threading.local()
        self._connections: list[sqlite3.Connection] = []
        self._lock = threading.Lock()

        db = self._db
        db.executescript(_SCHEMA)
        db.execute(
            "INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        if photo_dir is None and not self._shared_memory:
            photo_dir = Path(self.path).resolve().parent / "fotos"
        self.photo_dir = Path(photo_dir) if photo_dir else None
        if self.photo_dir:
            self.photo_dir.mkdir(parents=True, exist_ok=True)

    # -- Infrastruktur ----------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            getattr(self, "_dsn", self.path),
            isolation_level=None,
            uri=getattr(self, "_shared_memory", False),
            timeout=15,
            check_same_thread=False,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    @property
    def _db(self) -> sqlite3.Connection:
        connection = getattr(self._local, "connection", None)
        if connection is None:
            connection = self._connect()
            self._local.connection = connection
            with self._lock:
                self._connections.append(connection)
        return connection

    def close(self) -> None:
        with self._lock:
            for connection in self._connections:
                try:
                    connection.close()
                except sqlite3.Error:
                    pass
            self._connections.clear()
        self._local = threading.local()
        if self._keepalive is not None:
            self._keepalive.close()
            self._keepalive = None

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValidationError("Zeitstempel benötigt eine Zeitzone.")
        return now

    @contextmanager
    def _transaction(self):
        """Schreibende Transaktion mit sauberem Rückzug.

        Anlass: Scheiterte schon ``BEGIN IMMEDIATE`` an einer gesperrten
        Datenbank, versuchte die Fehlerbehandlung ein ``ROLLBACK`` ohne offene
        Transaktion. Dessen Fehler überdeckte den eigentlichen, und aus einer
        vorübergehenden Sperre wurde ein Serverfehler. Jetzt wird nur
        zurückgerollt, was begonnen wurde, und eine Sperre als vorübergehend
        gemeldet.
        """
        db = self._db
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if is_transient(exc):
                raise StorageUnavailable("Die Datenbank ist vorübergehend belegt. Bitte gleich noch einmal.") from exc
            raise
        try:
            yield db
            db.execute("COMMIT")
        except BaseException as original:
            if db.in_transaction:
                try:
                    db.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            if isinstance(original, sqlite3.OperationalError) and is_transient(original):
                raise StorageUnavailable(
                    "Die Datenbank ist vorübergehend belegt. Bitte gleich noch einmal."
                ) from original
            raise

    @staticmethod
    def _actor(actor: object) -> str:
        if not isinstance(actor, str) or not actor.strip():
            raise ValidationError("Bearbeitende Person fehlt.")
        return actor.strip()

    # -- Sendungen --------------------------------------------------------

    def create_entry(
        self,
        fields: Fields,
        actor: str,
        *,
        local_date: date,
        entry_id: str | None = None,
    ) -> Entry:
        """Legt eine Sendung an oder liefert die bereits vorhandene zurück.

        Die zweite Übertragung derselben Kennung ist folgenlos. Das ist die
        Grundlage dafür, dass ein abgebrochener Upload gefahrlos wiederholt
        werden darf, ohne Dubletten im Postbuch zu erzeugen.
        """
        if not isinstance(fields, Fields):
            raise ValidationError("Ungültige Erfassungsdaten.")
        if type(local_date) is not date:
            raise ValidationError("Erfassungsdatum des Geräts fehlt.")
        if fields.status != "active":
            # Sonst ließe sich eine Sendung gleich storniert anlegen, ohne Begründung.
            raise ValidationError("Eine neue Sendung kann nicht storniert angelegt werden.")
        actor = self._actor(actor)
        now = self._now()
        entry_id = check_id(entry_id, "Kennung der Sendung") if entry_id is not None else new_id()

        if fields.shipment_date is None:
            fields = Fields(**{**_fields_kwargs(fields), "shipment_date": local_date})

        with self._transaction() as db:
            existing = db.execute("SELECT id FROM entries WHERE id = ?", (entry_id,)).fetchone()
            if not existing:
                number = self._reserve_number(fields.direction, fields.shipment_date.year)
                db.execute(
                    "INSERT INTO entries (id, number, created_at, current_version) VALUES (?, ?, ?, 1)",
                    (entry_id, number, _iso(now)),
                )
                self._insert_revision(entry_id, Revision(1, fields, actor, now))
        return self.get_entry(entry_id)

    def update_entry(
        self,
        entry_id: str,
        fields: Fields,
        actor: str,
        *,
        expected_version: int,
        reason: str = "",
    ) -> Entry:
        if not isinstance(fields, Fields):
            raise ValidationError("Ungültige Sendungsdaten.")
        if fields.shipment_date is None:
            raise ValidationError("Sendungsdatum fehlt.")
        actor = self._actor(actor)
        now = self._now()
        reason = clean_text(reason, "Grund")
        with self._transaction() as db:
            row = db.execute(
                "SELECT current_version FROM entries WHERE id = ?", (entry_id,)
            ).fetchone()
            if row is None:
                raise NotFound(f"Eintrag {entry_id} existiert nicht.")
            if type(expected_version) is not int:
                raise VersionConflict("Eintrag wurde zwischenzeitlich geändert. Bitte neu laden.")
            if row["current_version"] != expected_version:
                if self._is_replay(entry_id, row["current_version"], expected_version,
                                   fields, actor, reason):
                    return self.get_entry(entry_id)
                raise VersionConflict(
                    "Eintrag wurde zwischenzeitlich geändert. Bitte neu laden."
                )
            current = self._revision(entry_id, expected_version)
            if fields.status == "cancelled" and current.fields.status != "cancelled" and not reason:
                # Anlass: Über eine gewöhnliche Berichtigung mit ``status: cancelled``
                # ließ sich die Begründungspflicht der Stornierung umgehen.
                raise ValidationError("Eine Stornierung braucht eine Begründung.")
            if current.fields.status == "cancelled":
                if fields.status != "active":
                    raise ValidationError("Stornierte Sendungen können nicht bearbeitet werden.")
                if not reason:
                    raise ValidationError(
                        "Die Rücknahme einer Stornierung braucht eine Begründung."
                    )
            version = expected_version + 1
            self._insert_revision(entry_id, Revision(version, fields, actor, now, reason))
            db.execute("UPDATE entries SET current_version = ? WHERE id = ?", (version, entry_id))
        return self.get_entry(entry_id)

    def cancel_entry(
        self, entry_id: str, actor: str, *, expected_version: int, reason: str
    ) -> Entry:
        reason = clean_text(reason, "Grund")
        if not reason:
            raise ValidationError("Eine Stornierung braucht eine Begründung.")
        entry = self.get_entry(entry_id)
        if entry.current.fields.status == "cancelled":
            if self._is_replay(entry_id, entry.current.version, expected_version,
                               entry.current.fields, self._actor(actor), reason):
                return entry
            raise ValidationError("Der Eintrag ist bereits storniert.")
        fields = Fields(**{**_fields_kwargs(entry.current.fields), "status": "cancelled"})
        return self.update_entry(
            entry_id, fields, actor, expected_version=expected_version, reason=reason
        )

    def get_entry(self, entry_id: str) -> Entry:
        row = self._db.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
        if row is None:
            raise NotFound(f"Eintrag {entry_id} existiert nicht.")
        revisions = tuple(
            self._row_to_revision(r)
            for r in self._db.execute(
                "SELECT * FROM revisions WHERE entry_id = ? ORDER BY version", (entry_id,)
            )
        )
        photos = tuple(
            self._row_to_photo(p)
            for p in self._db.execute(
                "SELECT * FROM photos WHERE entry_id = ? ORDER BY added_at", (entry_id,)
            )
        )
        return Entry(id=row["id"], revisions=revisions, number=row["number"], photos=photos)

    def entries(
        self,
        *,
        query: str = "",
        direction: str | None = None,
        shipment_type: str | None = None,
        status: str | None = None,
        psp_element: str | None = None,
        contact_id: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> tuple[Entry, ...]:
        sql = [
            "SELECT e.id FROM entries e",
            "JOIN revisions r ON r.entry_id = e.id AND r.version = e.current_version",
            "WHERE 1 = 1",
        ]
        args: list = []
        if direction:
            sql.append("AND r.direction = ?")
            args.append(direction)
        if shipment_type:
            sql.append("AND r.shipment_type = ?")
            args.append(shipment_type)
        if status:
            sql.append("AND r.status = ?")
            args.append(status)
        if psp_element:
            sql.append("AND r.psp_element = ?")
            args.append(psp_element)
        if contact_id:
            sql.append("AND (r.sender_contact_id = ? OR r.recipient_contact_id = ?)")
            args.extend((contact_id, contact_id))
        if date_from:
            sql.append("AND r.shipment_date >= ?")
            args.append(date_from.isoformat())
        if date_to:
            sql.append("AND r.shipment_date <= ?")
            args.append(date_to.isoformat())
        words = normalise(query).split()
        if len(words) > MAX_SEARCH_WORDS:
            raise ValidationError(f"Höchstens {MAX_SEARCH_WORDS} Suchwörter.")
        for word in words:
            # Die Postbuchnummer hängt am Eintrag, nicht an der Fassung. Sie wird
            # deshalb eigens durchsucht, damit „2026-A-00042“ den Eintrag findet.
            sql.append("AND (r.search_text LIKE ? OR LOWER(IFNULL(e.number, '')) LIKE ?)")
            args.extend((f"%{word}%", f"%{word}%"))
        sql.append("ORDER BY r.shipment_date DESC, e.created_at DESC, e.id DESC")
        sql.append("LIMIT ? OFFSET ?")
        args.extend((max(1, min(int(limit), 1000)), max(0, min(int(offset), MAX_OFFSET))))
        ids = [r["id"] for r in self._db.execute(" ".join(sql), args)]
        return tuple(self.get_entry(i) for i in ids)

    def iter_entries(self, *, page_size: int = 500, **criteria):
        """Alle Treffer, seitenweise gelesen, ohne Obergrenze.

        Anlass: Export und Portosumme lasen über ``entries`` höchstens 1000
        Einträge und schnitten den Rest still ab. Eine Abrechnung mit mehr
        Sendungen war damit falsch, ohne dass es jemand bemerkte. Gelesen wird
        in einer Lesetransaktion, damit eine gleichzeitig angelegte Sendung die
        Seiten nicht verschiebt (sonst doppelte oder fehlende Zeilen).
        """
        criteria.pop("limit", None)
        criteria.pop("offset", None)
        db = self._db
        own = not db.in_transaction
        if own:
            db.execute("BEGIN")
        try:
            offset = 0
            while True:
                page = self.entries(**criteria, limit=page_size, offset=offset)
                yield from page
                if len(page) < page_size:
                    break
                offset += len(page)
        finally:
            if own and db.in_transaction:
                db.execute("COMMIT")

    def postage_summary(self, **criteria) -> dict:
        """Portosummen für die Kostenstellenabrechnung.

        Sendungen ohne Portoangabe werden gezählt, nicht als null Euro gewertet.
        Stornierte Sendungen bleiben außen vor.
        """
        criteria = {**criteria, "direction": "outgoing", "status": "active"}
        by_psp: dict[str, dict] = {}
        total = 0
        unknown = 0
        count = 0
        for entry in self.iter_entries(**criteria):
            fields = entry.current.fields
            count += 1
            key = fields.psp_element or ""
            bucket = by_psp.setdefault(key, {"psp_element": fields.psp_element, "cents": 0, "count": 0, "unknown": 0})
            bucket["count"] += 1
            if fields.postage_cents is None:
                unknown += 1
                bucket["unknown"] += 1
            else:
                total += fields.postage_cents
                bucket["cents"] += fields.postage_cents
        return {
            "count": count,
            "postage_cents": total,
            "without_postage": unknown,
            "by_psp_element": sorted(by_psp.values(), key=lambda b: (b["psp_element"] or "")),
        }

    # -- Fotos ------------------------------------------------------------

    def add_photo(
        self,
        entry_id: str,
        data: bytes,
        actor: str,
        *,
        media_type: str,
        filename: str = "",
        caption: str = "",
        photo_id: str | None = None,
    ) -> Photo:
        """Legt ein Belegfoto ab. Wiederholt gesendet, ist das folgenlos.

        Die Kennung wird zum Dateinamen und deshalb streng geprüft. Die Datei
        entsteht zuerst unter einem Zwischennamen und wird erst vollständig an
        ihren Platz gerückt; Datei und Datenbankzeile entstehen in einer
        Transaktion. Zwei gleichzeitige Übertragungen derselben Kennung
        ergeben ein Foto, kein Serverfehler, und ein Foto mit anderem Inhalt
        überschreibt nie ein vorhandenes.
        """
        actor = self._actor(actor)
        self.get_entry(entry_id)
        if media_type not in _ALLOWED_MEDIA:
            raise ValidationError(f"Nicht unterstütztes Dateiformat: {media_type}")
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise ValidationError("Leere Datei.")
        if len(data) > MAX_PHOTO_BYTES:
            raise ValidationError("Die Datei ist zu groß.")
        if not _signature_ok(media_type, data):
            raise ValidationError(f"Der Inhalt der Datei ist kein {media_type}.")
        if self.photo_dir is None:
            raise ValidationError("Für diesen Speicher ist kein Fotoverzeichnis eingerichtet.")
        photo_id = check_id(photo_id, "Kennung des Fotos") if photo_id else new_id()
        digest = hashlib.sha256(data).hexdigest()
        target = self._photo_path(photo_id, media_type)
        now = self._now()

        with self._transaction() as db:
            existing = db.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
            if existing:
                if existing["sha256"] != digest:
                    raise ValidationError(
                        "Diese Foto-Kennung ist bereits mit anderem Inhalt vergeben."
                    )
            else:
                self._write_file(target, bytes(data))
                try:
                    db.execute(
                        "INSERT INTO photos (id, entry_id, filename, media_type, byte_size, sha256,"
                        " caption, added_by, added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            photo_id,
                            entry_id,
                            _plain_line(filename, 256) or target.name,
                            media_type,
                            len(data),
                            digest,
                            _plain_line(caption, 512),
                            actor,
                            _iso(now),
                        ),
                    )
                except BaseException:
                    target.unlink(missing_ok=True)
                    raise
        return self.get_photo(photo_id)

    def _photo_path(self, photo_id: str, media_type: str) -> Path:
        """Pfad eines Fotos – nachweislich innerhalb der Fotoablage."""
        root = self.photo_dir.resolve()
        target = (root / f"{photo_id}{_ALLOWED_MEDIA[media_type]}").resolve()
        if target.parent != root:
            raise ValidationError("Kennung des Fotos ist ungültig.")
        return target

    @staticmethod
    def _write_file(target: Path, data: bytes) -> None:
        """Schreibt vollständig oder gar nicht.

        Ein Absturz oder eine volle Platte mitten im Schreiben hinterlässt
        höchstens eine Zwischendatei, nie ein halbes Belegfoto unter gültigem
        Namen.
        """
        temporary = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            with open(temporary, "xb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        except OSError as exc:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise StorageUnavailable(
                "Die Fotoablage ist nicht erreichbar oder voll. Das Foto bleibt auf dem Gerät "
                "und wird später übertragen."
            ) from exc

    def get_photo(self, photo_id: str) -> Photo:
        row = self._db.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
        if row is None:
            raise NotFound("Foto existiert nicht.")
        return self._row_to_photo(row)

    def photo_bytes(self, photo_id: str) -> bytes:
        """Liefert die Datei, nachdem sie gegen ihre Prüfsumme geprüft wurde.

        Ein Belegfoto, das sich in der Ablage verändert hat, wird nicht
        ausgeliefert, sondern als Unstimmigkeit gemeldet.
        """
        photo = self.get_photo(photo_id)
        if self.photo_dir is None:
            raise NotFound("Kein Fotoverzeichnis eingerichtet.")
        try:
            path = self._photo_path(photo.id, photo.media_type)
        except ValidationError as exc:
            raise NotFound("Bilddatei fehlt im Speicher.") from exc
        try:
            data = path.read_bytes()
        except FileNotFoundError as exc:
            raise NotFound("Bilddatei fehlt im Speicher.") from exc
        except OSError as exc:
            raise StorageUnavailable("Die Fotoablage ist nicht erreichbar.") from exc
        row = self._db.execute("SELECT sha256 FROM photos WHERE id = ?", (photo.id,)).fetchone()
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise IntegrityProblem(f"Fotodatei {photo.id} stimmt nicht mit ihrer Prüfsumme überein.")
        return data

    def remove_photo(self, photo_id: str, actor: str, *, reason: str = "") -> Photo:
        """Entfernt ein Foto aus der Ansicht und protokolliert das.

        Die Datei bleibt bis zu einem geregelten Löschlauf erhalten. Ein
        unprotokolliertes Entfernen gibt es nicht.
        """
        actor = self._actor(actor)
        photo = self.get_photo(photo_id)
        if not photo.active:
            return photo
        self._db.execute(
            "UPDATE photos SET removed_by = ?, removed_at = ?, caption = ? WHERE id = ?",
            (
                actor,
                _iso(self._now()),
                (photo.caption + (f" · entfernt: {_plain_line(reason, 400)}" if _plain_line(reason, 400) else "")).strip()[:512],
                photo_id,
            ),
        )
        return self.get_photo(photo_id)

    # -- Kontakte ---------------------------------------------------------

    def save_contact(self, contact: Contact, actor: str) -> Contact:
        actor = self._actor(actor)
        if not isinstance(contact, Contact):
            raise ValidationError("Ungültiger Kontakt.")
        check_id(contact.id, "Kennung des Kontakts")
        search = " ".join(contact.keys())
        self._db.execute(
            "INSERT INTO contacts (id, name, organisation, address, aliases_json, internal,"
            " psp_element, merged_into, search_text, updated_at, updated_by)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET name = excluded.name,"
            " organisation = excluded.organisation, address = excluded.address,"
            " aliases_json = excluded.aliases_json, internal = excluded.internal,"
            " psp_element = excluded.psp_element,"
            # Eine Bearbeitung über die Oberfläche kennt merged_into nicht. Ohne
            # COALESCE hob jedes Speichern einer Dublette ihre Zusammenführung auf.
            " merged_into = COALESCE(excluded.merged_into, contacts.merged_into),"
            " search_text = excluded.search_text, updated_at = excluded.updated_at,"
            " updated_by = excluded.updated_by",
            (
                contact.id,
                contact.name,
                contact.organisation,
                contact.address,
                json.dumps(list(contact.aliases), ensure_ascii=False),
                1 if contact.internal else 0,
                contact.psp_element,
                contact.merged_into,
                search,
                _iso(self._now()),
                actor,
            ),
        )
        return self.get_contact(contact.id)

    def get_contact(self, contact_id: str) -> Contact:
        row = self._db.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
        if row is None:
            raise NotFound("Kontakt existiert nicht.")
        return self._row_to_contact(row)

    def contacts(self, *, query: str = "", limit: int = 200, include_merged: bool = False):
        sql = ["SELECT * FROM contacts WHERE 1 = 1"]
        args: list = []
        if not include_merged:
            sql.append("AND merged_into IS NULL")
        for word in normalise(query).split()[:MAX_SEARCH_WORDS]:
            sql.append("AND search_text LIKE ?")
            args.append(f"%{word}%")
        sql.append("ORDER BY organisation, name LIMIT ?")
        args.append(max(1, min(int(limit), 1000)))
        return tuple(self._row_to_contact(r) for r in self._db.execute(" ".join(sql), args))

    def merge_contacts(self, source_id: str, target_id: str, actor: str) -> Contact:
        """Führt eine Dublette auf einen Zielkontakt zusammen.

        Bereits erfasste Sendungen behalten ihren damaligen Adressstand. Nur
        künftige Erfassungen greifen auf den Zielkontakt zu.
        """
        actor = self._actor(actor)
        if source_id == target_id:
            raise ValidationError("Quelle und Ziel sind identisch.")
        source = self.get_contact(source_id)
        target = self.get_contact(target_id)
        if target.merged_into:
            raise ValidationError("Der Zielkontakt ist selbst eine Dublette.")
        aliases = tuple(
            dict.fromkeys(
                (*target.aliases, source.label, source.name, source.organisation, *source.aliases)
            )
        )
        merged = Contact(
            id=target.id,
            name=target.name,
            organisation=target.organisation,
            address=target.address,
            aliases=tuple(a for a in aliases if a and a != target.label),
            internal=target.internal,
            psp_element=target.psp_element,
        )
        self.save_contact(merged, actor)
        self._db.execute(
            "UPDATE contacts SET merged_into = ?, updated_at = ?, updated_by = ? WHERE id = ?",
            (target.id, _iso(self._now()), actor, source.id),
        )
        return self.get_contact(target.id)

    # -- interne Helfer ---------------------------------------------------

    def _is_replay(self, entry_id, current_version, expected_version, fields, actor, reason) -> bool:
        """Ist dieser Vorgang genau der, der die aktuelle Fassung erzeugt hat?

        Anlass: Der Server bucht eine Berichtigung, die Bestätigung geht auf dem
        Rückweg verloren (Funkloch, Zeitüberschreitung). Das Gerät sendet den
        Vorgang erneut, nun auf veralteter Fassung, und erhielt einen Konflikt
        mit sich selbst – eine Stornierung „bereits storniert“. Gleiche Person,
        gleiche Felder, gleiche Begründung auf der unmittelbar folgenden Fassung
        gelten deshalb als Wiederholung und werden mit dem Stand beantwortet.
        Eine Änderung einer anderen Person bleibt ein Konflikt.
        """
        if type(expected_version) is not int or current_version != expected_version + 1:
            return False
        latest = self._revision(entry_id, current_version)
        return latest.actor == actor and latest.reason == reason and latest.fields == fields

    def _reserve_number(self, direction: str, year: int) -> str:
        self._db.execute(
            "INSERT INTO counters (direction, year, used) VALUES (?, ?, 0)"
            " ON CONFLICT(direction, year) DO NOTHING",
            (direction, year),
        )
        self._db.execute(
            "UPDATE counters SET used = used + 1 WHERE direction = ? AND year = ?",
            (direction, year),
        )
        used = self._db.execute(
            "SELECT used FROM counters WHERE direction = ? AND year = ?", (direction, year)
        ).fetchone()["used"]
        return postbuch_number(direction, year, used)

    def _insert_revision(self, entry_id: str, revision: Revision) -> None:
        fields = revision.fields
        self._db.execute(
            "INSERT INTO revisions (entry_id, version, recorded_at, actor, reason, fields_json,"
            " direction, shipment_date, shipment_type, status, postage_cents, psp_element,"
            " sender_contact_id, recipient_contact_id, search_text)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                entry_id,
                revision.version,
                _iso(revision.recorded_at),
                revision.actor,
                revision.reason,
                json.dumps(fields.as_dict(), ensure_ascii=False),
                fields.direction,
                fields.shipment_date.isoformat() if fields.shipment_date else None,
                fields.shipment_type,
                fields.status,
                fields.postage_cents,
                fields.psp_element,
                fields.sender.contact_id,
                fields.recipient.contact_id,
                normalise(f"{fields.searchable()} {entry_id}"),
            ),
        )

    def _revision(self, entry_id: str, version: int) -> Revision:
        row = self._db.execute(
            "SELECT * FROM revisions WHERE entry_id = ? AND version = ?", (entry_id, version)
        ).fetchone()
        if row is None:
            raise NotFound("Revision existiert nicht.")
        return self._row_to_revision(row)

    @staticmethod
    def _row_to_revision(row: sqlite3.Row) -> Revision:
        return Revision(
            version=row["version"],
            fields=Fields.from_dict(json.loads(row["fields_json"])),
            actor=row["actor"],
            recorded_at=datetime.fromisoformat(row["recorded_at"]),
            reason=row["reason"] or "",
        )

    @staticmethod
    def _row_to_photo(row: sqlite3.Row) -> Photo:
        return Photo(
            id=row["id"],
            entry_id=row["entry_id"],
            filename=row["filename"],
            media_type=row["media_type"],
            byte_size=row["byte_size"],
            caption=row["caption"] or "",
            added_by=row["added_by"],
            added_at=datetime.fromisoformat(row["added_at"]),
            removed_by=row["removed_by"],
            removed_at=_from_iso(row["removed_at"]),
        )

    @staticmethod
    def _row_to_contact(row: sqlite3.Row) -> Contact:
        return Contact(
            id=row["id"],
            name=row["name"],
            organisation=row["organisation"],
            address=row["address"],
            aliases=tuple(json.loads(row["aliases_json"])),
            internal=bool(row["internal"]),
            psp_element=row["psp_element"],
            merged_into=row["merged_into"],
        )


def _fields_kwargs(fields: Fields) -> dict:
    return {
        "direction": fields.direction,
        "sender": fields.sender,
        "recipient": fields.recipient,
        "description": fields.description,
        "shipment_type": fields.shipment_type,
        "shipment_date": fields.shipment_date,
        "postage_cents": fields.postage_cents,
        "psp_element": fields.psp_element,
        "status": fields.status,
        "note": fields.note,
    }
