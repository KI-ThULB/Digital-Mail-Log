"""Digitales Postbuch – Fachkern, Speicherung und Schnittstelle.

* ``domain``   Fachliche Regeln. Kein Netz, keine Datenbank, keine Zeitzonenannahmen.
* ``storage``  Dauerhafte Speicherung in SQLite, Revisionen fortschreibend.
* ``api``      JSON-Schnittstelle als WSGI-Anwendung.
* ``matching`` Kontaktvorschläge und Dublettenhinweise, regelbasiert.
* ``server``   Entwicklungsserver. Nicht für den Betrieb; siehe docs/BETRIEB.md.

Die Web-App liegt in ``web/`` und spricht ausschließlich über ``api`` mit dieser
Seite.
"""

# Einzige Quelle der Fassung. Die Schnittstelle meldet sie unter
# /api/v1/session, die Web-App zeigt sie in der Fußzeile an und registriert
# den Service Worker als ``sw.js?v=<Fassung>``. Eine neue Fassung erneuert so
# die Zwischenspeicher, ohne dass sie an zweiter Stelle nachgetragen wird.
# Bei jeder Änderung, die ausgeliefert wird, hochzählen.
__version__ = "0.3.0"
