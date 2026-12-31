#!/usr/bin/env bash
# venue-watchdog.sh — the automatic hard reset, host-side. Probes the
# venue distro's door services from outside the distro; three failed
# probes in a row run the manual reset, at most once an hour. Its
# state lives beside the script, on the host, so a distro that cannot
# boot cannot take its own recovery with it.
set -u
DISTRO="${VENUE_DISTRO:-venue-ubuntu}"
HERE="$(cd "$(dirname "$0")" && pwd)"
STATE="$HERE/.watchdog-state"
NEED="${VENUE_WATCHDOG_FAILURES:-3}"

if [ "${1:-}" = "--install-timer" ]; then
  SIBLING="${VENUE_WATCHDOG_SIBLING:-Ubuntu}"
  if ! timeout 30 wsl.exe -d "$SIBLING" -u root --exec systemctl is-system-running >/dev/null 2>&1; then
    echo "watchdog timer not armed: sibling distro $SIBLING is not running systemd."
    echo "The watchdog stands as a host script at $HERE/venue-watchdog.sh — run it from any host scheduler, or by hand."
    exit 0
  fi
  case "$HERE" in
    /mnt/*) SIBLING_HERE="$HERE" ;;
    /[a-z]/*) SIBLING_HERE="/mnt${HERE}" ;;
    *) SIBLING_HERE="$HERE" ;;
  esac
  printf '[Unit]\nDescription=venue watchdog (automatic hard reset)\n\n[Service]\nType=oneshot\nExecStart=/bin/bash %s/venue-watchdog.sh\n' "$SIBLING_HERE" \
    | timeout 30 wsl.exe -d "$SIBLING" -u root --exec tee /etc/systemd/system/venue-watchdog.service >/dev/null
  printf '[Unit]\nDescription=venue watchdog timer\n\n[Timer]\nOnBootSec=2min\nOnUnitActiveSec=5min\n\n[Install]\nWantedBy=timers.target\n' \
    | timeout 30 wsl.exe -d "$SIBLING" -u root --exec tee /etc/systemd/system/venue-watchdog.timer >/dev/null
  timeout 30 wsl.exe -d "$SIBLING" -u root --exec systemctl daemon-reload
  timeout 30 wsl.exe -d "$SIBLING" -u root --exec systemctl enable --now venue-watchdog.timer
  echo "watchdog timer armed in sibling distro $SIBLING (5-minute probes of $DISTRO)."
  exit 0
fi

fails=0
last_reset=0
if [ -f "$STATE" ]; then
  read -r fails last_reset < "$STATE" || true
fi
now="$(date +%s)"

state="$(timeout 30 wsl.exe -d "$DISTRO" --exec systemctl is-active ssh tailscaled 2>/dev/null | tr -d '\r' | paste -sd' ' - || true)"
if [ "$state" = "active active" ]; then
  printf '0 %s\n' "$last_reset" > "$STATE"
  echo "watchdog: door healthy ($DISTRO)"
  exit 0
fi

fails=$((fails + 1))
echo "watchdog: door probe failed for $DISTRO ($fails/$NEED, services='${state:-no answer}')"
if [ "$fails" -ge "$NEED" ] && [ $((now - last_reset)) -ge 3600 ]; then
  printf '0 %s\n' "$now" > "$STATE"
  echo "watchdog: resetting $DISTRO"
  exec bash "$HERE/venue-reset.sh"
fi
printf '%s %s\n' "$fails" "$last_reset" > "$STATE"
