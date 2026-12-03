#!/bin/bash
# Stellt eine Sicherung wieder her.
#
#   wiederherstellen.sh                 zeigt die vorhandenen Sicherungen
#   wiederherstellen.sh 20261203-123000 stellt diesen Stand wieder her
#
# Der Server wird dafür angehalten. Der bisherige Stand wird nicht gelöscht,
# sondern nach datenbank/vor-wiederherstellung-<Zeit>/ verschoben: Eine
# Wiederherstellung soll selbst rückgängig zu machen sein.
set -euo pipefail

DATEN="${POSTBUCH_TESTDATEN:-$HOME/Postbuch-Test}"
# shellcheck source=/dev/null
source "$DATEN/umgebung.sh"
AGENT="de.thulb.postbuch.test"

if [ $# -eq 0 ]; then
  echo "Vorhandene Sicherungen:"
  ls -1 "$DATEN/sicherungen" | grep '^20' || echo "  (keine)"
  exit 0
fi

QUELLE="$DATEN/sicherungen/$1"
if [ ! -f "$QUELLE/postbuch.sqlite3" ]; then
  echo "Keine Sicherung unter $QUELLE" >&2
  exit 1
fi

DOMAENE="gui/$(id -u)"
launchctl bootout "$DOMAENE/$AGENT" 2>/dev/null || true
# Warten, bis gunicorn die Datenbank freigegeben hat.
for _ in $(seq 1 20); do
  lsof -nP -iTCP:8000 -sTCP:LISTEN >/dev/null 2>&1 || break
  sleep 0.5
done

BEISEITE="$DATEN/datenbank/vor-wiederherstellung-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BEISEITE"
for datei in "$POSTBUCH_DB" "$POSTBUCH_DB-wal" "$POSTBUCH_DB-shm"; do
  [ -e "$datei" ] && mv "$datei" "$BEISEITE/"
done
[ -d "$POSTBUCH_FOTOS" ] && mv "$POSTBUCH_FOTOS" "$BEISEITE/fotos"

cp "$QUELLE/postbuch.sqlite3" "$POSTBUCH_DB"
if [ -d "$QUELLE/fotos" ]; then
  cp -R "$QUELLE/fotos" "$POSTBUCH_FOTOS"
else
  mkdir -p "$POSTBUCH_FOTOS"
fi

launchctl bootstrap "$DOMAENE" "$HOME/Library/LaunchAgents/$AGENT.plist"
echo "Stand $1 wiederhergestellt. Der vorige Stand liegt in $BEISEITE"
