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

now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
printf '{"stamped_at":"%s","host_free_gb":%s,"distro_free_gb":%s,"floor_gb":%s,"floor_ok":%s,"ssh":"%s","tailscaled":"%s"}\n' \
  "$now" "${host_free_gb:-null}" "${distro_free_gb:-null}" "$FLOOR_GB" "$floor_ok" \
  "$ssh_state" "$ts_state" > "$STAMP.tmp"
mv "$STAMP.tmp" "$STAMP"
