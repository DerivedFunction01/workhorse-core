#!/usr/bin/env bash
# venue-keeper — the in-distro keeper (spec requirements 4 and 6). Runs on
# the venue-keeper timer. Three duties: watch the services the venue door
# stands on and restart a dead one; guard the host drive floor (read from
# the host C: mount, the real host figure) and stamp the state where the
# VM-side measures read it; reclaim freed blocks back to the host.
set -u
WORKSPACE="${VENUE_WORKSPACE:-/workspace}"
FLOOR_GB="${VENUE_HOST_FLOOR_GB:-15}"
STAMP="$WORKSPACE/keeper/health.json"
mkdir -p "$(dirname "$STAMP")"

for svc in ssh tailscaled; do
  systemctl is-active --quiet "$svc" || systemctl restart "$svc" || true
done

host_free_gb=""
if [ -d /mnt/c ]; then
  host_free_gb="$(df -BG --output=avail /mnt/c 2>/dev/null | tail -1 | tr -dc '0-9')"
fi
distro_free_gb="$(df -BG --output=avail / 2>/dev/null | tail -1 | tr -dc '0-9')"

floor_ok=true
if [ -n "$host_free_gb" ] && [ "$host_free_gb" -lt "$FLOOR_GB" ]; then
  floor_ok=false
fi

fstrim / >/dev/null 2>&1 || true

ssh_state="$(systemctl is-active ssh || true)"
ts_state="$(systemctl is-active tailscaled || true)"

# Hard-reset escalation, the automatic form: a door service still down at
# stamp time, after the restart attempt above, counts a bad pass. Three
# bad passes in a row hard-reset the distro itself (a systemd reboot
# cycles the whole userspace, the in-distro power cut), at most once an
# hour so a fault that survives reboot cannot loop it.
RESET_STATE="$WORKSPACE/keeper/reset-state"
bad=0
last_reset=0
if [ -f "$RESET_STATE" ]; then
  read -r bad last_reset < "$RESET_STATE" || true
fi
if [ "$ssh_state" = "active" ] && [ "$ts_state" = "active" ]; then
  bad=0
else
  bad=$((bad + 1))
fi
printf '%s %s\n' "$bad" "$last_reset" > "$RESET_STATE.tmp"
mv "$RESET_STATE.tmp" "$RESET_STATE"

now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
printf '{"stamped_at":"%s","host_free_gb":%s,"distro_free_gb":%s,"floor_gb":%s,"floor_ok":%s,"ssh":"%s","tailscaled":"%s"}\n' \
  "$now" "${host_free_gb:-null}" "${distro_free_gb:-null}" "$FLOOR_GB" "$floor_ok" \
  "$ssh_state" "$ts_state" > "$STAMP.tmp"
mv "$STAMP.tmp" "$STAMP"

now_epoch="$(date -u +%s)"
if [ "$bad" -ge 3 ] && [ $((now_epoch - last_reset)) -ge 3600 ]; then
  printf '0 %s\n' "$now_epoch" > "$RESET_STATE.tmp"
  mv "$RESET_STATE.tmp" "$RESET_STATE"
  systemctl reboot || true
fi
