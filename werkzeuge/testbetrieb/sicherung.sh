#!/bin/bash
# Sichert Datenbank und Belegfotos der Test-App. Täglich vom launchd-Agenten
# de.thulb.postbuch.sicherung aufgerufen, vor jeder Aktualisierung von
# einrichten.sh.
#
# Die Datenbank wird über die Backup-API von SQLite kopiert, nicht mit cp:
# Bei laufendem Server liegen Teile der Daten noch in der WAL-Datei, eine
# Dateikopie wäre dann unvollständig oder beschädigt. Die Kopie wird danach
# mit integrity_check geprüft. Die Fotos werden mit rsync übernommen, unveränderte
# Dateien als harte Verweise auf die vorige Sicherung, damit 14 Stände nicht
# vierzehnmal Platz kosten.
set -euo pipefail

DATEN="${POSTBUCH_TESTDATEN:-$HOME/Postbuch-Test}"
BEHALTEN="${POSTBUCH_SICHERUNGEN_BEHALTEN:-14}"
# shellcheck source=/dev/null
source "$DATEN/umgebung.sh"

ZIEL_WURZEL="$DATEN/sicherungen"
STEMPEL="$(date +%Y%m%d-%H%M%S)"
ZIEL="$ZIEL_WURZEL/$STEMPEL"
ARBEIT="$ZIEL_WURZEL/.$STEMPEL.unfertig"
mkdir -p "$ARBEIT"

VORIGE="$(find "$ZIEL_WURZEL" -mindepth 1 -maxdepth 1 -type d -name '20*' | sort | tail -n 1)"

"$POSTBUCH_PYTHON" -I - "$POSTBUCH_DB" "$ARBEIT/postbuch.sqlite3" <<'PY'
import sqlite3, sys
quelle, ziel = sys.argv[1], sys.argv[2]
q = sqlite3.connect(quelle, timeout=30)
z = sqlite3.connect(ziel)
with z:
    q.backup(z)
ergebnis = z.execute("PRAGMA integrity_check").fetchone()[0]
eintraege = z.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
z.execute("PRAGMA journal_mode = DELETE")
z.close(); q.close()
if ergebnis != "ok":
    sys.exit(f"Sicherung beschädigt: {ergebnis}")
print(f"{eintraege} Einträge gesichert")
PY

if [ -d "$POSTBUCH_FOTOS" ]; then
  if [ -n "$VORIGE" ] && [ -d "$VORIGE/fotos" ]; then
    rsync -a --link-dest="$VORIGE/fotos" "$POSTBUCH_FOTOS/" "$ARBEIT/fotos/"
  else
    rsync -a "$POSTBUCH_FOTOS/" "$ARBEIT/fotos/"
  fi
fi

# Erst vollständig, dann unter dem endgültigen Namen. Eine abgebrochene
# Sicherung zählt so nie als die jüngste.
mv "$ARBEIT" "$ZIEL"
rm -rf "$ZIEL_WURZEL"/.*.unfertig 2>/dev/null || true

# Nur die jüngsten Stände behalten.
find "$ZIEL_WURZEL" -mindepth 1 -maxdepth 1 -type d -name '20*' | sort -r | tail -n +"$((BEHALTEN + 1))" |
  while read -r alt; do rm -rf "$alt"; done

echo "$(date '+%Y-%m-%d %H:%M:%S') Sicherung $STEMPEL fertig"
