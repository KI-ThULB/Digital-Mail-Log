#!/bin/bash
# Richtet die Test-App auf diesem Mac ein oder aktualisiert sie.
#
#   werkzeuge/testbetrieb/einrichten.sh            Stand von HEAD
#   werkzeuge/testbetrieb/einrichten.sh <Commit>   bestimmter Stand
#
# Aus dem Arbeitsordner aufrufen. Der Code wird nach ~/Postbuch-Test/app
# kopiert (git archive), statt aus dem Arbeitsordner zu laufen. Anlass: Der
# Arbeitsordner liegt in Nextcloud und wechselt mit jedem Zweig. Die Test-App
# soll über Wochen stabil bleiben und sich nur ändern, wenn sie bewusst
# aktualisiert wird. Eingerichtet wird nur, was committet ist.
#
# Der Datenordner liegt bewusst nicht in Nextcloud oder iCloud: SQLite im
# WAL-Betrieb verträgt keine Synchronisation, die Dateien einzeln überträgt.
# Datenbank, Fotos, Sicherungen und rollen.json bleiben bei einer
# Aktualisierung unberührt, vorher wird gesichert.
set -euo pipefail

REPO="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
REF="${1:-HEAD}"
DATEN="${POSTBUCH_TESTDATEN:-$HOME/Postbuch-Test}"
AGENTEN="$HOME/Library/LaunchAgents"
DOMAENE="gui/$(id -u)"

case "$DATEN" in
  *Nextcloud*|*"Mobile Documents"*|*iCloud*)
    echo "Der Datenordner darf nicht in einem synchronisierten Ordner liegen: $DATEN" >&2
    exit 1 ;;
esac

# Python mit gunicorn. Der Pfad wird festgehalten, weil launchd nur einen
# knappen PATH kennt und dort das Python des Systems ohne gunicorn fände.
PY="${POSTBUCH_PYTHON:-$(command -v python3)}"
if ! "$PY" -c 'import gunicorn' 2>/dev/null; then
  echo "gunicorn fehlt für $PY. Bitte: $PY -m pip install --user gunicorn" >&2
  exit 1
fi
if [ ! -f "$REPO/web/vendor/tesseract/tesseract.min.js" ]; then
  echo "Hinweis: Texterkennung fehlt. Vorher ./web/vendor/hole-tesseract.sh ausführen." >&2
fi

COMMIT="$(git -C "$REPO" rev-parse --verify "$REF^{commit}")"
FASSUNG="$(git -C "$REPO" show "$COMMIT:postbuch/__init__.py" | sed -n 's/^__version__ = "\(.*\)"/\1/p')"
echo "Richte Fassung $FASSUNG ein (Commit ${COMMIT:0:9})"

mkdir -p "$DATEN"/{datenbank,fotos,sicherungen,protokoll}
chmod 700 "$DATEN"

if [ ! -f "$DATEN/rollen.json" ]; then
  # Ohne Rollendatei gilt seit E16 nur „lesen“.
  printf '{"%s": "verwalten"}\n' "$(id -un)" > "$DATEN/rollen.json"
fi

cat > "$DATEN/umgebung.sh" <<UMGEBUNG
# Erzeugt von einrichten.sh. Änderungen gehen bei der nächsten Einrichtung verloren.
export POSTBUCH_PYTHON="$PY"
export POSTBUCH_DB="$DATEN/datenbank/postbuch.sqlite3"
export POSTBUCH_FOTOS="$DATEN/fotos"
export POSTBUCH_ROLLEN="$DATEN/rollen.json"
export POSTBUCH_WEB="$DATEN/app/web"
# Feste Kennung ohne Anmeldung. Nur zulässig, weil der Server allein an
# 127.0.0.1 lauscht. Im Betrieb niemals setzen (docs/BETRIEB.md).
export POSTBUCH_DEV_USER="$(id -un)"
UMGEBUNG

# Vor einer Aktualisierung sichern.
if [ -f "$DATEN/datenbank/postbuch.sqlite3" ] && [ -x "$DATEN/app/werkzeuge/testbetrieb/sicherung.sh" ]; then
  "$DATEN/app/werkzeuge/testbetrieb/sicherung.sh"
fi

# Neuen Stand vollständig auspacken, erst dann austauschen.
NEU="$DATEN/app.neu"
rm -rf "$NEU"
mkdir -p "$NEU"
git -C "$REPO" archive "$COMMIT" | tar -x -C "$NEU"
if [ -d "$REPO/web/vendor/tesseract" ]; then
  cp -R "$REPO/web/vendor/tesseract" "$NEU/web/vendor/tesseract"
fi
printf 'Fassung %s\nCommit %s\nEingerichtet %s\n' "$FASSUNG" "$COMMIT" "$(date '+%Y-%m-%d %H:%M:%S')" > "$NEU/EINGERICHTET.txt"

launchctl bootout "$DOMAENE/de.thulb.postbuch.test" 2>/dev/null || true
launchctl bootout "$DOMAENE/de.thulb.postbuch.sicherung" 2>/dev/null || true

# Den vorigen Stand eine Aktualisierung lang aufheben, für den Rückweg.
rm -rf "$DATEN/app.vorher"
[ -d "$DATEN/app" ] && mv "$DATEN/app" "$DATEN/app.vorher"
mv "$NEU" "$DATEN/app"

mkdir -p "$AGENTEN"
for agent in de.thulb.postbuch.test de.thulb.postbuch.sicherung; do
  sed "s|@DATEN@|$DATEN|g" "$DATEN/app/werkzeuge/testbetrieb/$agent.plist.vorlage" > "$AGENTEN/$agent.plist"
  plutil -lint -s "$AGENTEN/$agent.plist"
  launchctl bootstrap "$DOMAENE" "$AGENTEN/$agent.plist"
done

# Warten, bis der Server antwortet.
for _ in $(seq 1 40); do
  if ANTWORT="$(curl -fsS http://127.0.0.1:8000/api/v1/health 2>/dev/null)"; then
    echo "Server läuft: $ANTWORT"
    echo "Adresse: http://127.0.0.1:8000/"
    exit 0
  fi
  sleep 0.5
done
echo "Der Server antwortet nicht. Protokoll: $DATEN/protokoll/server.log" >&2
tail -n 20 "$DATEN/protokoll/server.log" >&2 || true
exit 1
