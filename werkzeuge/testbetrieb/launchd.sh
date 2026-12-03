# Hilfsfunktionen für launchd, eingebunden von einrichten.sh,
# wiederherstellen.sh und entfernen.sh.
#
# Anlass: ``launchctl bootout`` kehrt zurück, bevor der Dienst abgemeldet ist.
# Ein unmittelbar folgendes ``bootstrap`` scheiterte beim Durchspielen der
# Wiederherstellung mit „Input/output error“, und der Server blieb aus.

DOMAENE="gui/$(id -u)"

agent_anhalten() {
  local agent="$1"
  launchctl bootout "$DOMAENE/$agent" 2>/dev/null || true
  for _ in $(seq 1 40); do
    launchctl print "$DOMAENE/$agent" >/dev/null 2>&1 || return 0
    sleep 0.25
  done
  echo "Warnung: $agent ist nach zehn Sekunden noch angemeldet." >&2
}

agent_starten() {
  local agent="$1"
  for _ in $(seq 1 10); do
    launchctl bootstrap "$DOMAENE" "$HOME/Library/LaunchAgents/$agent.plist" 2>/dev/null && return 0
    sleep 0.5
  done
  # Letzter Versuch mit sichtbarer Fehlermeldung.
  launchctl bootstrap "$DOMAENE" "$HOME/Library/LaunchAgents/$agent.plist"
}

server_bereit() {
  for _ in $(seq 1 40); do
    curl -fsS http://127.0.0.1:8000/api/v1/health 2>/dev/null && return 0
    sleep 0.5
  done
  return 1
}
