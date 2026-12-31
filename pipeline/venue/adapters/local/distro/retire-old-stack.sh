#!/usr/bin/env bash
# retire-old-stack.sh — the archive act for the container venue stack
# (spec 2026-12-31, D4). Run on the host, in Git Bash or a WSL terminal,
# ONLY after two preconditions stand: the FS-3 cargo on the stack's bind
# mount has been read and re-homed, and the replacement distro has passed
# its cold and disk proofs. Docker Desktop itself is NOT touched: the
# owner keeps it for other work. This script removes only the venue
# stack's own estate: its compose project (containers, named volumes,
# network), its two built images, and, on the explicit second pass, the
# instance directory. The disk shrink is printed, not run: compacting a
# vhdx is an administrator act on the host.
set -euo pipefail

STACK_DIR="${VENUE_STACK_DIR:-$HOME/muse-compute}"
DISTRO="${VENUE_OLD_DISTRO:-Ubuntu}"

if [ "${VENUE_RETIRE_CONFIRM:-}" != "1" ]; then
  echo "refusing: set VENUE_RETIRE_CONFIRM=1 once the FS-3 cargo is re-homed and the new distro's proofs stand" >&2
  exit 2
fi

echo "stopping the venue compose project at $STACK_DIR (distro $DISTRO)..."
wsl.exe -d "$DISTRO" -- bash -lc "cd '$STACK_DIR' && docker compose down -v --remove-orphans"

echo "removing the stack's built images (other Docker work is untouched)..."
wsl.exe -d "$DISTRO" -- bash -lc "docker image rm muse-compute-ubuntu muse-compute-tailscale 2>/dev/null || true; docker system prune -f"

if [ "${2:-}" = "--with-instance-dir" ]; then
  echo "removing the instance directory $STACK_DIR..."
  wsl.exe -d "$DISTRO" -- bash -lc "rm -rf '$STACK_DIR'"
else
  echo "instance directory kept at $STACK_DIR; re-run with --with-instance-dir to remove it"
fi

cat <<'EOF'
Stack estate removed. The space returns to the C: drive only when the
vhdx files compact; deleting inside a distro never shrinks its disk file.
Docker Desktop reclaims its own data disk on its next restart after the
prune above. For an immediate shrink of either disk, in an administrator
PowerShell:
  wsl --shutdown
  Optimize-VHD -Path "$env:LOCALAPPDATA\Docker\wsl\data\ext4.vhdx" -Mode Full
The Ubuntu distro's own vhdx (LocalState\ext4.vhdx under its Packages
folder) compacts the same way. The owner's Ubuntu distro itself, Docker
Desktop, and the new venue distro are not part of this act.
EOF
