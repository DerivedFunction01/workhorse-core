#!/usr/bin/env bash
# venue-reset.sh — the manual hard reset of the local venue: a full power
# cut of the distro and a clean start, for the wedge no service restart
# cures. Run in Git Bash on the host. The keeper carries the automatic
# form (it reboots the distro itself when a door service stays down
# across its passes); this script is the by-hand form.
set -u
DISTRO="${VENUE_DISTRO:-venue-ubuntu}"
HERE="$(cd "$(dirname "$0")" && pwd)"
echo "hard reset: terminating distro $DISTRO..."
wsl.exe --terminate "$DISTRO" || true
sleep 2
exec bash "$HERE/venue-up.sh"
