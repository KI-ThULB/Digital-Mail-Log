#!/bin/bash
# Entfernt die Test-App von diesem Mac.
#
#   entfernen.sh          hält den Server an, entfernt Agenten und Code.
#                         Daten, Fotos, Sicherungen und Protokolle bleiben.
#   entfernen.sh --alles  löscht nach Rückfrage auch den Datenordner.
#
# Die Daten bleiben ohne ausdrücklichen Wunsch stehen: Eine Testerfassung
# über Wochen ist das eigentliche Ergebnis des Tests.
set -euo pipefail

DATEN="${POSTBUCH_TESTDATEN:-$HOME/Postbuch-Test}"
# shellcheck source=launchd.sh
source "$(dirname "$0")/launchd.sh"

for agent in de.thulb.postbuch.test de.thulb.postbuch.sicherung; do
  agent_anhalten "$agent"
  rm -f "$HOME/Library/LaunchAgents/$agent.plist"
done
rm -rf "$DATEN/app" "$DATEN/app.neu" "$DATEN/app.vorher"
echo "Server angehalten, Agenten und Code entfernt."

if [ "${1:-}" = "--alles" ]; then
  read -r -p "Auch $DATEN mit Datenbank, Fotos und Sicherungen löschen? Zum Bestätigen 'löschen' eingeben: " antwort
  if [ "$antwort" = "löschen" ]; then
    rm -rf "$DATEN"
    echo "$DATEN gelöscht."
  else
    echo "Nichts gelöscht."
  fi
else
  echo "Die Daten liegen weiter in $DATEN."
fi
