"""JSON-Schnittstelle als WSGI-Anwendung.

Bewusst ohne Web-Rahmenwerk: die Anwendung läuft mit der Standardbibliothek,
lässt sich aber unverändert hinter gunicorn, uWSGI oder Apache mod_wsgi
betreiben. Das hält die Menge des zu prüfenden Fremdcodes klein, was in einer
öffentlichen Einrichtung ein echter Vorteil ist.

Anmeldung
---------
Diese Anwendung führt **keine eigene Benutzerverwaltung**. Sie erwartet die
Kennung der angemeldeten Person in einem Kopffeld, das ein vorgelagerter
Webserver setzt (Shibboleth, Kerberos, mod_auth_openidc). Dieses Kopffeld muss
der Webserver bei jeder Anfrage von außen **überschreiben**, sonst kann es
gefälscht werden. Ohne eingerichteten Vorschalt-Webserver startet die Anwendung
nur im ausdrücklich gekennzeichneten Einzelplatz-Entwicklungsmodus.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import sqlite3
from datetime import date, datetime, timezone
from urllib.parse import parse_qs

from . import __version__, matching
from .domain import (
    DIRECTIONS,
    SHIPMENT_TYPES,
    Contact,
    Fields,
    NotFound,
    ValidationError,
    VersionConflict,
    check_id,
    format_postage,
    new_id,
    parse_iso_date,
)
from .storage import MAX_PHOTO_BYTES, IntegrityProblem, Store, StorageUnavailable, is_transient

__all__ = ["Application", "create_app", "SECURITY_HEADERS"]

log = logging.getLogger("postbuch")

MAX_BODY = MAX_PHOTO_BYTES + 64 * 1024
# JSON ist Text: 200 Vorgänge mit großzügigen Feldern passen in wenige hundert
# Kilobyte. Zwölf Megabyte JSON zu zerlegen, band den Server ohne Anlass.
MAX_JSON_BODY = 4 * 1024 * 1024
MAX_QUERY_CHARS = 500

# Kopffelder jeder Antwort der Schnittstelle. Die Antworten sind Daten, keine
# Seiten: nichts davon darf als Dokument laufen, eingebettet oder mit einer
# Herkunftsangabe an Dritte weitergereicht werden.
SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; sandbox"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
)

# Werte, mit denen der Browser eine Anfrage als von der eigenen Seite stammend
# kennzeichnet. „same-site“ genügt nicht: unter uni-jena.de liegen auch Seiten,
# die nicht zur Anwendung gehören.
_OWN_FETCH_SITES = {"same-origin", "none"}
_STATE_CHANGING = {"POST", "PUT", "PATCH", "DELETE"}
# Zeichen, mit denen Excel und LibreOffice eine Zelle als Formel lesen.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
_ACTOR = re.compile(r"[^\x00-\x1f\x7f]{1,128}")

ROLES = ("lesen", "erfassen", "verwalten")
_RIGHTS = {
    "lesen": {"read"},
    "erfassen": {"read", "write"},
    "verwalten": {"read", "write", "admin"},
}


class ApiError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra


class Application:
    """WSGI-Anwendung des Postbuchs."""

    def __init__(
        self,
        store: Store,
        *,
        user_header: str = "HTTP_X_REMOTE_USER",
        roles: dict | None = None,
        default_role: str = "erfassen",
        development_user: str | None = None,
    ):
        self.store = store
        self.user_header = user_header
        self.roles = dict(roles or {})
        if default_role not in ROLES:
            raise ValueError(f"Unbekannte Rolle: {default_role}")
        self.default_role = default_role
        self.development_user = development_user

    # -- WSGI -------------------------------------------------------------

    def __call__(self, environ, start_response):
        try:
            status, headers, body = self._handle(environ)
        except ApiError as exc:
            if exc.status in (401, 403):
                log.warning(
                    "Zugriff abgewiesen (%s): %s %s – %s",
                    exc.status,
                    environ.get("REQUEST_METHOD"),
                    environ.get("PATH_INFO"),
                    exc.message,
                )
            status, headers, body = self._error(exc.status, exc.message, **exc.extra)
        except ValidationError as exc:
            status, headers, body = self._error(422, str(exc))
        except VersionConflict as exc:
            status, headers, body = self._error(409, str(exc), code="version_conflict")
        except NotFound as exc:
            status, headers, body = self._error(404, str(exc))
        except (StorageUnavailable, sqlite3.OperationalError) as exc:
            if isinstance(exc, sqlite3.OperationalError) and not is_transient(exc):
                log.exception("Datenbankfehler bei %s %s", environ.get("REQUEST_METHOD"),
                              environ.get("PATH_INFO"))
                status, headers, body = self._error(500, "Unerwarteter Serverfehler.")
            else:
                # Vorübergehend: gesperrte Datenbank, fehlende Fotoablage. Der
                # Vorgang bleibt auf dem Gerät und gelingt beim nächsten Versuch.
                log.warning("Vorübergehend nicht verfügbar: %s", exc)
                status, headers, body = self._error(
                    503, str(exc) if isinstance(exc, StorageUnavailable)
                    else "Die Datenbank ist vorübergehend belegt. Bitte gleich noch einmal.",
                    code="retry",
                )
                headers = [*headers, ("Retry-After", "5")]
        except IntegrityProblem as exc:
            log.error("Unstimmigkeit in der Ablage: %s", exc)
            status, headers, body = self._error(500, str(exc), code="integrity")
        except Exception:  # pragma: no cover - unerwartete Fehler
            log.exception("Unerwarteter Fehler bei %s %s", environ.get("REQUEST_METHOD"),
                          environ.get("PATH_INFO"))
            status, headers, body = self._error(500, "Unerwarteter Serverfehler.")
        headers = [*headers, *SECURITY_HEADERS]
        start_response(status, headers)
        return [body]

    def _handle(self, environ):
        path = environ.get("PATH_INFO", "/")
        method = environ.get("REQUEST_METHOD", "GET").upper()
        if not path.startswith("/api/"):
            raise ApiError(404, "Unbekannter Pfad.")
        route = path[len("/api/v1") :] if path.startswith("/api/v1") else None
        if route is None:
            raise ApiError(404, "Unbekannte Schnittstellenversion. Erwartet wird /api/v1.")

        if route == "/health" and method == "GET":
            return self._json(200, {"status": "ok", "schema": "v1", "version": __version__})

        actor, rights = self._identify(environ)
        if method in _STATE_CHANGING:
            self._same_origin_only(environ)
        query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=False)

        if route == "/session" and method == "GET":
            return self._json(
                200,
                {
                    "actor": actor,
                    "rights": sorted(rights),
                    "shipment_types": list(SHIPMENT_TYPES),
                    "directions": list(DIRECTIONS),
                    "development_mode": self.development_user is not None,
                    # Die Web-App vergleicht diese Angabe mit der Fassung, die
                    # sie geladen hat, und bietet bei Abweichung das Neuladen an.
                    "version": __version__,
                },
            )

        handlers = [
            (r"^/entries$", {"GET": self._list_entries, "POST": self._create_entry}),
            (r"^/entries/([^/]+)$", {"GET": self._get_entry, "PUT": self._update_entry}),
            (r"^/entries/([^/]+)/cancel$", {"POST": self._cancel_entry}),
            (r"^/entries/([^/]+)/photos$", {"POST": self._add_photo}),
            (r"^/photos/([^/]+)$", {"GET": self._get_photo, "DELETE": self._remove_photo}),
            (r"^/contacts$", {"GET": self._list_contacts, "POST": self._save_contact}),
            (r"^/contacts/suggest$", {"GET": self._suggest_contacts}),
            (r"^/contacts/duplicates$", {"GET": self._duplicate_contacts}),
            (r"^/contacts/([^/]+)/merge$", {"POST": self._merge_contacts}),
            (r"^/summary/postage$", {"GET": self._postage_summary}),
            (r"^/export\.csv$", {"GET": self._export_csv}),
            (r"^/sync$", {"POST": self._sync}),
        ]
        for pattern, methods in handlers:
            match = re.match(pattern, route)
            if not match:
                continue
            handler = methods.get(method)
            if handler is None:
                raise ApiError(405, f"{method} ist auf {route} nicht zulässig.")
            # Kennungen im Pfad sind Teil des Dateinamens oder des Kopffelds
            # einer Antwort. Was nicht wie eine Kennung aussieht, gibt es nicht.
            for value in match.groups():
                try:
                    check_id(value)
                except ValidationError as exc:
                    raise NotFound("Unbekannte Kennung.") from exc
            return handler(environ, actor, rights, query, *match.groups())
        raise ApiError(404, "Unbekannter Pfad.")

    # -- Identität --------------------------------------------------------

    def _identify(self, environ) -> tuple[str, set]:
        raw = environ.get(self.user_header) or ""
        actor = raw.strip()
        if actor and not _ACTOR.fullmatch(actor):
            # Früher still auf 128 Zeichen gekürzt: zwei verschiedene Kennungen
            # konnten so zu einer werden. Steuerzeichen gelangten in die Historie.
            raise ApiError(401, "Die übergebene Benutzerkennung ist ungültig.")
        if not actor:
            if self.development_user is None:
                raise ApiError(
                    401,
                    "Nicht angemeldet. Der vorgelagerte Webserver hat keine Benutzerkennung "
                    "übergeben.",
                )
            actor = self.development_user
        role = self.roles.get(actor, self.default_role)
        if role not in _RIGHTS:
            raise ApiError(403, f"Unbekannte Rolle für {actor}.")
        return actor, set(_RIGHTS[role])

    @staticmethod
    def _same_origin_only(environ) -> None:
        """Schreibende Anfragen nur von der eigenen Seite.

        Anlass (CSRF): Die Anmeldung hängt am Sitzungscookie des vorgelagerten
        Webservers. Eine fremde Seite konnte deshalb im Namen einer angemeldeten
        Person Einträge anlegen, etwa mit einem Formular, das JSON als
        ``text/plain`` sendet. Zwei Riegel: Moderne Browser kennzeichnen mit
        ``Sec-Fetch-Site``, woher eine Anfrage stammt. Unabhängig davon nimmt
        die Schnittstelle JSON nur mit ``Content-Type: application/json`` an –
        diese Angabe kann eine fremde Seite ohne Zustimmung des Servers nicht
        setzen.
        """
        site = (environ.get("HTTP_SEC_FETCH_SITE") or "").strip().lower()
        if site and site not in _OWN_FETCH_SITES:
            raise ApiError(403, "Schreibende Anfragen sind nur von der Anwendung selbst zulässig.")

    @staticmethod
    def _require(rights: set, needed: str) -> None:
        if needed not in rights:
            raise ApiError(403, "Für diesen Vorgang fehlt die Berechtigung.")

    # -- Sendungen --------------------------------------------------------

    def _list_entries(self, environ, actor, rights, query, *args):
        self._require(rights, "read")
        criteria = self._criteria(query)
        entries = self.store.entries(**criteria)
        return self._json(
            200,
            {
                "entries": [e.as_dict() for e in entries],
                "count": len(entries),
                "criteria": {k: _plain(v) for k, v in criteria.items()},
            },
        )

    def _create_entry(self, environ, actor, rights, query, *args):
        self._require(rights, "write")
        payload = self._body_json(environ)
        entry_id = payload.pop("id", None)
        entry_id = check_id(entry_id, "Kennung der Sendung") if entry_id not in (None, "") else new_id()
        local_date = parse_iso_date(payload.pop("local_date", None)) or _today()
        fields = Fields.from_dict(payload)
        entry = self.store.create_entry(fields, actor, local_date=local_date, entry_id=entry_id)
        return self._json(201, entry.as_dict(with_history=True))

    def _get_entry(self, environ, actor, rights, query, entry_id):
        self._require(rights, "read")
        entry = self.store.get_entry(entry_id)
        return self._json(200, entry.as_dict(with_history=True))

    def _update_entry(self, environ, actor, rights, query, entry_id):
        self._require(rights, "write")
        payload = self._body_json(environ)
        expected = payload.pop("expected_version", None)
        reason = payload.pop("reason", "")
        if not isinstance(expected, int):
            raise ApiError(400, "expected_version fehlt. Ohne sie wäre stilles Überschreiben möglich.")
        payload.pop("id", None)
        fields = Fields.from_dict(payload)
        entry = self.store.update_entry(
            entry_id, fields, actor, expected_version=expected, reason=_text(reason)
        )
        return self._json(200, entry.as_dict(with_history=True))

    def _cancel_entry(self, environ, actor, rights, query, entry_id):
        self._require(rights, "write")
        payload = self._body_json(environ)
        expected = payload.get("expected_version")
        if not isinstance(expected, int):
            raise ApiError(400, "expected_version fehlt.")
        entry = self.store.cancel_entry(
            entry_id, actor, expected_version=expected, reason=_text(payload.get("reason"))
        )
        return self._json(200, entry.as_dict(with_history=True))

    # -- Fotos ------------------------------------------------------------

    def _add_photo(self, environ, actor, rights, query, entry_id):
        self._require(rights, "write")
        media_type = (environ.get("CONTENT_TYPE") or "").split(";")[0].strip()
        data = self._body_bytes(environ)
        photo = self.store.add_photo(
            entry_id,
            data,
            actor,
            media_type=media_type,
            filename=_first(query, "filename", ""),
            caption=_first(query, "caption", ""),
            photo_id=_first(query, "id", "") or None,
        )
        return self._json(201, photo.as_dict())

    def _get_photo(self, environ, actor, rights, query, photo_id):
        self._require(rights, "read")
        photo = self.store.get_photo(photo_id)
        data = self.store.photo_bytes(photo_id)
        # Bilder zeigt der Browser an; ein PDF wird heruntergeladen, statt im
        # Ursprung der Anwendung mit seinen eigenen Skripten zu laufen.
        disposition = "attachment" if photo.media_type == "application/pdf" else "inline"
        headers = [
            ("Content-Type", photo.media_type),
            ("Content-Length", str(len(data))),
            ("Cache-Control", "private, max-age=0, no-store"),
            ("Content-Disposition", f'{disposition}; filename="{check_id(photo.id)}"'),
        ]
        return "200 OK", headers, data

    def _remove_photo(self, environ, actor, rights, query, photo_id):
        self._require(rights, "write")
        photo = self.store.remove_photo(photo_id, actor, reason=_first(query, "reason", ""))
        return self._json(200, photo.as_dict())

    # -- Kontakte ---------------------------------------------------------

    def _list_contacts(self, environ, actor, rights, query, *args):
        self._require(rights, "read")
        contacts = self.store.contacts(query=_first(query, "query", ""))
        return self._json(200, {"contacts": [c.as_dict() for c in contacts]})

    def _save_contact(self, environ, actor, rights, query, *args):
        self._require(rights, "write")
        payload = self._body_json(environ)
        aliases = payload.get("aliases") or []
        if not isinstance(aliases, list) or not all(isinstance(a, str) for a in aliases):
            raise ValidationError("aliases muss eine Liste von Texten sein.")
        contact_id = payload.get("id")
        contact = Contact(
            id=check_id(contact_id, "Kennung des Kontakts") if contact_id else new_id(),
            name=payload.get("name", ""),
            organisation=payload.get("organisation", ""),
            address=payload.get("address", ""),
            aliases=tuple(aliases),
            internal=payload.get("internal") is True,
            psp_element=payload.get("psp_element"),
        )
        return self._json(201, self.store.save_contact(contact, actor).as_dict())

    def _suggest_contacts(self, environ, actor, rights, query, *args):
        self._require(rights, "read")
        text = _first(query, "text", "")
        found = matching.suggest(text, self.store.contacts(limit=1000))
        return self._json(
            200,
            {"suggestions": [{"score": s, "contact": c.as_dict()} for s, c in found]},
        )

    def _duplicate_contacts(self, environ, actor, rights, query, *args):
        self._require(rights, "admin")
        groups = matching.duplicate_groups(self.store.contacts(limit=1000))
        return self._json(
            200, {"groups": [[c.as_dict() for c in group] for group in groups]}
        )

    def _merge_contacts(self, environ, actor, rights, query, source_id):
        self._require(rights, "admin")
        payload = self._body_json(environ)
        target_id = str(payload.get("target_id") or "")
        if not target_id:
            raise ApiError(400, "target_id fehlt.")
        return self._json(200, self.store.merge_contacts(source_id, target_id, actor).as_dict())

    # -- Auswertung -------------------------------------------------------

    def _postage_summary(self, environ, actor, rights, query, *args):
        self._require(rights, "read")
        criteria = self._criteria(query)
        criteria.pop("direction", None)
        criteria.pop("status", None)
        summary = self.store.postage_summary(**criteria)
        summary["postage"] = format_postage(summary["postage_cents"])
        return self._json(200, summary)

    def _export_csv(self, environ, actor, rights, query, *args):
        self._require(rights, "read")
        criteria = self._criteria(query)
        # Alle Treffer, nicht nur die erste Seite (siehe Store.iter_entries).
        entries = self.store.iter_entries(**criteria)
        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter=";", quoting=csv.QUOTE_MINIMAL)
        writer.writerow(
            [
                "Postbuchnummer",
                "Richtung",
                "Sendungsdatum",
                "Sendungsart",
                "Absender",
                "Absenderanschrift",
                "Empfänger",
                "Empfängeranschrift",
                "Beschreibung",
                "Porto EUR",
                "PSP-Element",
                "Status",
                "Fassung",
                "Zuletzt bearbeitet",
                "Bearbeitet von",
                "Fotos",
                "Kennung",
            ]
        )
        for entry in entries:
            f = entry.current.fields
            writer.writerow(
                _cell(value)
                for value in [
                    entry.number or "",
                    "Eingang" if f.direction == "incoming" else "Ausgang",
                    f.shipment_date.isoformat() if f.shipment_date else "",
                    f.shipment_type,
                    f.sender.label,
                    f.sender.address.replace("\n", ", "),
                    f.recipient.label,
                    f.recipient.address.replace("\n", ", "),
                    f.description.replace("\n", " "),
                    format_postage(f.postage_cents),
                    f.psp_element or "",
                    "storniert" if f.status == "cancelled" else "gültig",
                    entry.current.version,
                    entry.current.recorded_at.isoformat(),
                    entry.current.actor,
                    len(entry.active_photos),
                    entry.id,
                ]
            )
        # Byte-Order-Mark, damit Excel die Umlaute richtig liest.
        body = ("﻿" + buffer.getvalue()).encode("utf-8")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        return (
            "200 OK",
            [
                ("Content-Type", "text/csv; charset=utf-8"),
                ("Content-Length", str(len(body))),
                ("Content-Disposition", f'attachment; filename="postbuch-{stamp}.csv"'),
            ],
            body,
        )

    # -- Offline-Warteschlange -------------------------------------------

    def _sync(self, environ, actor, rights, query, *args):
        """Nimmt offline erfasste Vorgänge gesammelt entgegen.

        Jeder Vorgang wird einzeln beantwortet. Ein fehlerhafter Vorgang hält
        die übrigen nicht auf, damit eine einzelne unsaubere Erfassung nicht die
        ganze Warteschlange blockiert. Wiederholte Übertragung ist gefahrlos:
        ``create`` mit bekannter Kennung liefert den vorhandenen Eintrag.
        """
        self._require(rights, "write")
        payload = self._body_json(environ)
        operations = payload.get("operations")
        if not isinstance(operations, list):
            raise ApiError(400, "operations muss eine Liste sein.")
        if len(operations) > 200:
            raise ApiError(413, "Höchstens 200 Vorgänge je Übertragung.")
        results = []
        unavailable = None
        for index, operation in enumerate(operations):
            reference = None
            if unavailable is not None:
                # Nach einer vorübergehenden Störung nichts mehr anfangen: die
                # Reihenfolge der Warteschlange bleibt so erhalten.
                if isinstance(operation, dict):
                    reference = operation.get("client_ref") or operation.get("id")
                results.append(
                    {"index": index, "client_ref": _plain_ref(reference), "status": "retry",
                     "message": unavailable}
                )
                continue
            try:
                if not isinstance(operation, dict):
                    raise ValidationError("Vorgang muss ein Objekt sein.")
                reference = _plain_ref(operation.get("client_ref") or operation.get("id"))
                kind = operation.get("op")
                data = operation.get("data") or {}
                if not isinstance(data, dict):
                    raise ValidationError("data muss ein Objekt sein.")
                data = dict(data)
                if kind == "create":
                    entry_id = operation.get("id")
                    entry_id = (
                        check_id(entry_id, "Kennung der Sendung")
                        if entry_id not in (None, "") else new_id()
                    )
                    local_date = parse_iso_date(data.pop("local_date", None)) or _today()
                    entry = self.store.create_entry(
                        Fields.from_dict(data), actor, local_date=local_date, entry_id=entry_id
                    )
                elif kind == "update":
                    expected = operation.get("expected_version")
                    if type(expected) is not int:
                        raise ValidationError("expected_version fehlt.")
                    entry = self.store.update_entry(
                        check_id(operation.get("id"), "Kennung der Sendung"),
                        Fields.from_dict(data),
                        actor,
                        expected_version=expected,
                        reason=_text(operation.get("reason")),
                    )
                elif kind == "cancel":
                    expected = operation.get("expected_version")
                    if type(expected) is not int:
                        raise ValidationError("expected_version fehlt.")
                    entry = self.store.cancel_entry(
                        check_id(operation.get("id"), "Kennung der Sendung"),
                        actor,
                        expected_version=expected,
                        reason=_text(operation.get("reason")),
                    )
                else:
                    raise ValidationError(f"Unbekannter Vorgang: {kind!r}")
                results.append(
                    {"index": index, "client_ref": reference, "status": "ok", "entry": entry.as_dict()}
                )
            except VersionConflict as exc:
                results.append(
                    {
                        "index": index,
                        "client_ref": reference,
                        "status": "conflict",
                        "message": str(exc),
                        "entry": _safe_entry(self.store, operation.get("id")),
                    }
                )
            except (ValidationError, NotFound, KeyError, TypeError, ValueError) as exc:
                results.append(
                    {
                        "index": index,
                        "client_ref": reference,
                        "status": "rejected",
                        "message": str(exc) or exc.__class__.__name__,
                    }
                )
            except (StorageUnavailable, sqlite3.OperationalError) as exc:
                if isinstance(exc, sqlite3.OperationalError) and not is_transient(exc):
                    # Kein vorübergehender Fehler: wie jeder unerwartete Fehler nur
                    # dieser Vorgang, nie die ganze Übertragung.
                    log.exception("Vorgang %s der Übertragung abgewiesen", index)
                    results.append(
                        {"index": index, "client_ref": reference, "status": "rejected",
                         "message": "Dieser Vorgang ließ sich nicht verarbeiten."}
                    )
                    continue
                log.warning("Übertragung unterbrochen, vorübergehend: %s", exc)
                unavailable = (
                    str(exc) if isinstance(exc, StorageUnavailable)
                    else "Die Datenbank ist vorübergehend belegt."
                )
                results.append(
                    {"index": index, "client_ref": reference, "status": "retry", "message": unavailable}
                )
            except Exception:  # noqa: BLE001 - ein einzelner Vorgang darf nie alle blockieren
                # Anlass: Ein einziger unerwartet gebauter Vorgang führte zu einem
                # Serverfehler für die ganze Übertragung. Die Web-App sendet ihre
                # Warteschlange stets vollständig – sie blieb damit dauerhaft
                # stecken, auch für alle gültigen Erfassungen dahinter.
                log.exception("Vorgang %s der Übertragung abgewiesen", index)
                results.append(
                    {
                        "index": index,
                        "client_ref": reference,
                        "status": "rejected",
                        "message": "Dieser Vorgang ließ sich nicht verarbeiten.",
                    }
                )
        return self._json(200, {"results": results})

    # -- Hilfen -----------------------------------------------------------

    def _criteria(self, query) -> dict:
        criteria: dict = {}
        for key in ("query", "direction", "shipment_type", "status", "psp_element", "contact_id"):
            value = _first(query, key, "")
            if len(value) > MAX_QUERY_CHARS:
                raise ApiError(400, f"{key} ist zu lang.")
            if value:
                criteria[key] = value
        for key in ("date_from", "date_to"):
            value = _first(query, key, "")
            if value:
                criteria[key] = parse_iso_date(value)
        limit = _first(query, "limit", "")
        if limit:
            if not re.fullmatch(r"-?[0-9]{1,9}", limit):
                raise ApiError(400, "limit muss eine Zahl sein.")
            criteria["limit"] = int(limit)
        offset = _first(query, "offset", "")
        if offset:
            # Vorher führte eine zu große Zahl zu einem Überlauf in SQLite und
            # damit zu einem Serverfehler.
            if not re.fullmatch(r"-?[0-9]{1,9}", offset):
                raise ApiError(400, "offset muss eine Zahl bis 999999999 sein.")
            criteria["offset"] = int(offset)
        if criteria.get("direction") and criteria["direction"] not in DIRECTIONS:
            raise ApiError(400, "direction muss incoming oder outgoing sein.")
        return criteria

    def _body_bytes(self, environ) -> bytes:
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError as exc:
            raise ApiError(400, "Ungültige Inhaltslänge.") from exc
        if length <= 0:
            raise ApiError(400, "Leerer Anfragerumpf.")
        if length > MAX_BODY:
            raise ApiError(413, "Anfrage ist zu groß.")
        return environ["wsgi.input"].read(length)

    def _body_json(self, environ) -> dict:
        media_type = (environ.get("CONTENT_TYPE") or "").split(";")[0].strip().lower()
        if media_type != "application/json":
            raise ApiError(415, "Erwartet wird Content-Type: application/json.")
        raw = self._body_bytes(environ)
        if len(raw) > MAX_JSON_BODY:
            raise ApiError(413, "Anfrage ist zu groß.")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError) as exc:
            # ValueError deckt auch Zahlen mit Tausenden Stellen ab, RecursionError
            # tief verschachtelte Listen. Beides war ein Serverfehler.
            raise ApiError(400, "Der Anfragerumpf ist kein gültiges JSON.") from exc
        if not isinstance(data, dict):
            raise ApiError(400, "Erwartet wird ein JSON-Objekt.")
        return data

    @staticmethod
    def _json(status: int, payload) -> tuple:
        body = json.dumps(payload, ensure_ascii=False, indent=None).encode("utf-8")
        return (
            f"{status} {_REASONS.get(status, 'OK')}",
            [
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
            ],
            body,
        )

    def _error(self, status: int, message: str, **extra) -> tuple:
        return self._json(status, {"error": message, **extra})


_REASONS = {
    200: "OK",
    201: "Created",
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    409: "Conflict",
    413: "Payload Too Large",
    415: "Unsupported Media Type",
    422: "Unprocessable Entity",
    500: "Internal Server Error",
    503: "Service Unavailable",
}


def _first(query: dict, key: str, default: str = "") -> str:
    values = query.get(key)
    return values[0].strip() if values and values[0] is not None else default


def _plain(value):
    return value.isoformat() if isinstance(value, date) else value


def _text(value) -> str:
    """Begründungen: Text oder nichts. Eine Liste wird nicht zu „['a']“."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError("Die Begründung muss ein Text sein.")
    return value


def _plain_ref(value):
    """Rückverweis des Geräts, unverändert zurückgegeben, aber nur als Text."""
    return value if isinstance(value, str) and len(value) <= 128 else None


def _cell(value):
    """Entschärft eine Zelle für Tabellenkalkulationen (CSV-Injektion).

    Anlass: Ein Absender „=HYPERLINK(…)“ oder ein PSP-Element „=1+2“ stand
    unverändert im Export und wurde in Excel als Formel ausgeführt. Ein
    vorangestelltes Hochkomma lässt den Text als Text erscheinen. Angewandt nur
    auf Text, nicht auf die von der Anwendung erzeugten Zahlen.
    """
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def _today() -> date:
    return datetime.now().date()


def _safe_entry(store: Store, entry_id):
    try:
        return store.get_entry(entry_id).as_dict()
    except (NotFound, TypeError):
        return None


def create_app(
    database: str | None = None,
    *,
    photo_dir: str | None = None,
    development_user: str | None = None,
) -> Application:
    """Baut die Anwendung aus Umgebungsvariablen.

    ``POSTBUCH_DB``            Pfad zur SQLite-Datei
    ``POSTBUCH_FOTOS``         Verzeichnis für Belegfotos
    ``POSTBUCH_USER_HEADER``   Kopffeld mit der Benutzerkennung
    ``POSTBUCH_ROLLEN``        JSON-Datei mit ``{"kennung": "rolle"}``
    ``POSTBUCH_STANDARDROLLE`` Rolle für nicht aufgeführte Kennungen
    ``POSTBUCH_DEV_USER``      Nur für Entwicklung: feste Kennung ohne Anmeldung
    """
    database = database or os.environ.get("POSTBUCH_DB", "postbuch.sqlite3")
    photo_dir = photo_dir or os.environ.get("POSTBUCH_FOTOS") or None
    roles = load_roles(os.environ.get("POSTBUCH_ROLLEN"))
    header = os.environ.get("POSTBUCH_USER_HEADER", "X-Remote-User")
    header = "HTTP_" + header.upper().replace("-", "_")
    development_user = development_user or os.environ.get("POSTBUCH_DEV_USER")
    if development_user:
        log.warning(
            "ENTWICKLUNGSMODUS: Anfragen ohne Anmeldung laufen als %r. Im Betrieb "
            "POSTBUCH_DEV_USER niemals setzen.",
            development_user,
        )
    return Application(
        Store(database, photo_dir=photo_dir),
        user_header=header,
        roles=roles,
        # Vorgabe „lesen“ (E16): wer schreiben darf, steht in der Rollendatei.
        default_role=os.environ.get("POSTBUCH_STANDARDROLLE", "lesen"),
        development_user=development_user,
    )


def load_roles(path: str | None) -> dict:
    """Liest die Rollendatei und bricht bei jedem Zweifel ab.

    Anlass: Fehlte die angegebene Datei, etwa nach einem Tippfehler im Pfad,
    lief die Anwendung stillschweigend ohne Rollen weiter und gab allen die
    Standardrolle. Ein Fehler in der Rechtevergabe soll beim Start auffallen,
    nicht im Betrieb.
    """
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            roles = json.load(handle)
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Rollendatei {path} ist nicht lesbar: {exc}") from exc
    if not isinstance(roles, dict) or not all(
        isinstance(k, str) and v in ROLES for k, v in roles.items()
    ):
        raise RuntimeError(
            f"Rollendatei {path}: erwartet wird {{\"kennung\": \"lesen|erfassen|verwalten\"}}."
        )
    return roles
