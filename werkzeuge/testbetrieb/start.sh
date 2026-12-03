#!/bin/bash
# Startet die Test-App mit gunicorn. Aufgerufen vom launchd-Agenten
# de.thulb.postbuch.test, von Hand nur zur Fehlersuche.
#
# Ein Arbeiterprozess mit vier Threads: Die Postbuchnummer ist fortlaufend,
# mehrere Prozesse auf derselben SQLite-Datei blockierten sich gegenseitig
# (docs/BETRIEB.md, Punkt 4). Nur 127.0.0.1: Der Testbetrieb läuft mit fester
# Kennung ohne Anmeldung (POSTBUCH_DEV_USER), das darf kein anderes Gerät
# erreichen.
set -euo pipefail

DATEN="${POSTBUCH_TESTDATEN:-$HOME/Postbuch-Test}"
# shellcheck source=/dev/null
source "$DATEN/umgebung.sh"

cd "$DATEN/app"
exec "$POSTBUCH_PYTHON" -m gunicorn \
  --workers 1 --threads 4 \
  --bind 127.0.0.1:8000 \
  --timeout 60 --graceful-timeout 10 \
  --error-logfile - \
  "postbuch.server:create_web_app()"
