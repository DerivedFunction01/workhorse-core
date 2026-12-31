#!/usr/bin/env bash
# venue-reset.sh — the manual hard reset of the local venue: a full power
# cut of the distro and a clean start, for the wedge no service restart
# cures. Run in Git Bash on the host. The host-side keeper carries the
# automatic form: it runs this script when the door stays down across
# its passes.
set -u
case "$(uname -r)" in
  *[Mm]icrosoft*|*WSL*)
    echo "refusing: venue-reset runs from Git Bash on the Windows side, not from inside WSL" >&2
    exit 2
    ;;
esac
DISTRO="${VENUE_DISTRO:-venue-ubuntu}"
HERE="$(cd "$(dirname "$0")" && pwd)"
echo "hard reset: terminating distro $DISTRO..."
wsl.exe --terminate "$DISTRO" || true
sleep 2
exec bash "$HERE/venue-up.sh"
