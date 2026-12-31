#!/usr/bin/env bash
# venue-up.sh — the one startup act for the local venue (spec requirement 6).
# Run in Git Bash on the host. Starts the venue distro; systemd inside it
# starts sshd, the Tailscale client, and the keeper. Waits until the door
# answers, then prints the distro's mesh address. Idempotent: running it
# against a venue already up is a no-op that reports the address.
set -u
case "$(uname -r)" in
  *[Mm]icrosoft*|*WSL*)
    echo "refusing: venue-up runs from Git Bash on the Windows side, not from inside WSL" >&2
    exit 2
    ;;
esac
DISTRO="${VENUE_DISTRO:-venue-ubuntu}"
export MSYS_NO_PATHCONV=1
TIMEOUT_S="${VENUE_UP_TIMEOUT_S:-180}"

wsl.exe -d "$DISTRO" --exec /bin/true >/dev/null 2>&1

deadline=$((SECONDS + TIMEOUT_S))
while [ "$SECONDS" -lt "$deadline" ]; do
  state="$(wsl.exe -d "$DISTRO" --exec systemctl is-active ssh tailscaled 2>/dev/null | tr -d '\r' | paste -sd' ' -)"
  if [ "$state" = "active active" ]; then
    ip="$(wsl.exe -d "$DISTRO" --exec tailscale ip -4 2>/dev/null | tr -d '\r' | head -1)"
    echo "venue up: distro=$DISTRO ssh=active tailscale=active ip=${ip:-unknown}"
    exit 0
  fi
  sleep 5
done
echo "venue NOT up after ${TIMEOUT_S}s: distro=$DISTRO services='$state'" >&2
exit 1
