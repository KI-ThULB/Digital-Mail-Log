#!/bin/bash
# Macht die Test-App auf dem eigenen Telefon erreichbar, über Tailscale (E21).
#
#   werkzeuge/testbetrieb/telefon.sh        einschalten und Adresse nennen
#   werkzeuge/testbetrieb/telefon.sh aus    wieder ausschalten
#   werkzeuge/testbetrieb/telefon.sh status zeigen, was freigegeben ist
#
# Anlass: Im eduroam sehen sich Mac und Telefon nicht, und ohne HTTPS fehlen
# dem iPhone der Start ohne Netz und die Installation auf dem Home-Bildschirm.
# ``tailscale serve`` reicht die App nur innerhalb des eigenen Tailnet weiter,
# mit einem gültigen Zertifikat. Der Server lauscht weiter nur an 127.0.0.1.
#
# Nie ``tailscale funnel``: Das stellte die App ins offene Internet, und die
# Test-App läuft mit fester Kennung ohne Anmeldung (E19).
set -euo pipefail

PORT=8000

if command -v tailscale >/dev/null 2>&1; then
  TS=(tailscale)
elif [[ -x /Applications/Tailscale.app/Contents/MacOS/Tailscale ]]; then
  TS=(/Applications/Tailscale.app/Contents/MacOS/Tailscale)
else
  echo "Tailscale ist nicht installiert. Siehe docs/TESTBETRIEB-MAC.md, „Auf dem Telefon“." >&2
  exit 1
fi

if ! "${TS[@]}" status >/dev/null 2>&1; then
  echo "Tailscale ist nicht verbunden. Bitte die Tailscale-App öffnen und anmelden." >&2
  exit 1
fi

# Funnel darf nie an sein. Steht er an, wird er abgeschaltet, bevor irgendetwas
# freigegeben wird.
if "${TS[@]}" funnel status 2>/dev/null | grep -qi "funnel on"; then
  echo "Achtung: Funnel war eingeschaltet, die App war aus dem Internet erreichbar. Wird abgeschaltet." >&2
  "${TS[@]}" funnel reset >/dev/null 2>&1 || true
fi

case "${1:-an}" in
  aus)
    "${TS[@]}" serve --https=443 off
    echo "Die Test-App ist vom Telefon aus nicht mehr erreichbar."
    ;;
  status)
    "${TS[@]}" serve status
    ;;
  an)
    if ! curl -fsS "http://127.0.0.1:${PORT}/api/v1/health" >/dev/null; then
      echo "Die Test-App antwortet nicht auf Port ${PORT}. Erst werkzeuge/testbetrieb/einrichten.sh." >&2
      exit 1
    fi
    "${TS[@]}" serve --bg --https=443 "http://127.0.0.1:${PORT}"
    NAME="$("${TS[@]}" status --json | /usr/bin/python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
    echo
    echo "Am Telefon (Tailscale eingeschaltet) in Safari öffnen:"
    echo "  https://${NAME}/"
    echo "Dann Teilen → „Zum Home-Bildschirm“."
    ;;
  *)
    echo "Aufruf: $0 [an|aus|status]" >&2
    exit 2
    ;;
esac
