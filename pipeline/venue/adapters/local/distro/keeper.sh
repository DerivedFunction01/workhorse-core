#!/usr/bin/env bash
# venue-keeper — the host-side keeper (spec requirements 4 and 6). Runs
# in Git Bash on the Windows host, never inside a distro, and works on
# the venue distro from outside through wsl.exe: restart a dead door
# service, guard the host drive floor, reclaim freed blocks, stamp
# the health face, and hard-reset a distro that stays down.
set -u
case "$(uname -r)" in
  *[Mm]icrosoft*|*WSL*)
    echo "refusing: the keeper runs from Git Bash on the Windows side, not from inside WSL" >&2
    exit 2
    ;;
esac
DISTRO="${VENUE_DISTRO:-venue-ubuntu}"
# Git Bash rewrites path-shaped arguments for native executables; the
# distro-side paths below must reach wsl.exe exactly as written.
export MSYS_NO_PATHCONV=1
HERE="$(cd "$(dirname "$0")" && pwd)"
STATE="$HERE/.keeper-state"
STAMP="$HERE/.keeper-health.json"
FLOOR_GB="${VENUE_HOST_FLOOR_GB:-15}"
NEED="${VENUE_KEEPER_RESET_FAILURES:-3}"
INSTALL_DIR="${VENUE_INSTALL_DIR:-$HOME/venue-distro}"

case "${1:-}" in
  --install-task)
    if ! command -v powershell.exe >/dev/null 2>&1; then
      echo "keeper task not armed: powershell.exe is not on this host's path."
      echo "The keeper stands as a host script at $HERE/keeper.sh — run it from any host scheduler, or by hand."
      exit 0
    fi
    WIN_HERE="$(cygpath -w "$HERE")"
    BASH_EXE="$(cygpath -w "$(command -v bash)")"
    mkdir -p "$HERE/.bootstrap-work"
    PS1_FILE="$HERE/.bootstrap-work/install-keeper-task.ps1"
    cat > "$PS1_FILE" <<EOF
\$action = New-ScheduledTaskAction -Execute '$BASH_EXE' -Argument '-c "bash ''$WIN_HERE\\keeper.sh''"' -WorkingDirectory '$WIN_HERE'
\$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
\$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'venue-keeper' -Action \$action -Trigger \$trigger -Settings \$settings -Force | Out-Null
EOF
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(cygpath -w "$PS1_FILE")"
    echo "keeper task armed: Windows task 'venue-keeper' runs $HERE/keeper.sh every five minutes."
    exit 0
    ;;
esac

svc_state() {
  timeout 30 wsl.exe -d "$DISTRO" --exec systemctl is-active "$1" 2>/dev/null | tr -d '\r' || true
}

ssh_state="$(svc_state ssh)"
ts_state="$(svc_state tailscaled)"
for pair in "ssh:$ssh_state" "tailscaled:$ts_state"; do
  svc="${pair%%:*}"
  st="${pair#*:}"
  if [ "$st" != "active" ]; then
    timeout 30 wsl.exe -d "$DISTRO" -u root --exec systemctl restart "$svc" >/dev/null 2>&1 || true
  fi
done
ssh_state="$(svc_state ssh)"
ts_state="$(svc_state tailscaled)"

host_free_gb="$(df -BG --output=avail "$INSTALL_DIR" 2>/dev/null | tail -1 | tr -dc '0-9')"
vhdx_gb=""
vhdx_bytes="$(stat -c %s "$INSTALL_DIR/ext4.vhdx" 2>/dev/null || true)"
if [ -n "$vhdx_bytes" ]; then
  vhdx_gb=$((vhdx_bytes / 1000000000))
fi
floor_ok=true
if [ -n "$ssh_state" ]; then
  timeout 30 wsl.exe -d "$DISTRO" -u root --exec fstrim / >/dev/null 2>&1 || true
fi
if [ -n "$host_free_gb" ] && [ "$host_free_gb" -lt "$FLOOR_GB" ]; then
  floor_ok=false
fi

fails=0
last_reset=0
if [ -f "$STATE" ]; then
  read -r fails last_reset < "$STATE" || true
fi
if [ "$ssh_state" = "active" ] && [ "$ts_state" = "active" ]; then
  fails=0
else
  fails=$((fails + 1))
fi
printf '%s %s\n' "$fails" "$last_reset" > "$STATE.tmp"
mv "$STATE.tmp" "$STATE"

now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
printf '{"stamped_at":"%s","host_free_gb":%s,"vhdx_gb":%s,"floor_gb":%s,"floor_ok":%s,"ssh":"%s","tailscaled":"%s"}\n' \
  "$now" "${host_free_gb:-null}" "${vhdx_gb:-null}" "$FLOOR_GB" "$floor_ok" \
  "${ssh_state:-unknown}" "${ts_state:-unknown}" > "$STAMP.tmp"
mv "$STAMP.tmp" "$STAMP"

now_epoch="$(date +%s)"
if [ "$fails" -ge "$NEED" ] && [ $((now_epoch - last_reset)) -ge 3600 ]; then
  printf '0 %s\n' "$now_epoch" > "$STATE.tmp"
  mv "$STATE.tmp" "$STATE"
  echo "keeper: $DISTRO still down after $fails passes; hard reset"
  exec bash "$HERE/venue-reset.sh"
fi
