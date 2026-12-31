#!/usr/bin/env bash
# bootstrap-host.sh — the one-time host act for the dedicated venue distro
# (spec 2026-12-31, form (a), setup steps 1-3). Run once in Git Bash on the
# host, from this folder. Creates the distro as its own instance with a
# capped, sparse virtual disk, plants the venue key, and runs the in-distro
# setup. Idempotent: an existing distro skips the import and re-runs setup.
# Reinstall is a lifecycle act of the same script: VENUE_REINSTALL=1
# unregisters the existing distro (deleting its virtual disk) and imports
# fresh. After it completes, venue-up.sh is the only startup act the venue
# needs.
set -euo pipefail

DISTRO="${VENUE_DISTRO:-venue-ubuntu}"
REINSTALL="${VENUE_REINSTALL:-0}"
INSTALL_DIR="${VENUE_INSTALL_DIR:-$HOME/venue-distro}"
# The control plane lives and executes on the Windows side: a control
# script invoked from inside a distro is refused by name, so no host
# act can silently run from inside the thing it controls.
case "$(uname -r)" in
  *[Mm]icrosoft*|*WSL*)
    echo "refusing: bootstrap runs from Git Bash on the Windows side, not from inside WSL" >&2
    exit 2
    ;;
esac
VHD_CAP="${VENUE_VHD_CAP_GB:-64G}"
IMAGE_URL="${VENUE_IMAGE_URL:-https://cloud-images.ubuntu.com/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz}"
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$HERE/.bootstrap-work"
# Only the work dir is made here: the install dir is a Windows path the
# import itself creates, and making it from this shell (WSL bash) would
# plant a literal-named junk directory in the tree.
mkdir -p "$WORK"

# The venue public key (public material; the private half never leaves the
# VM's key store).
cat > "$WORK/venue.pub" <<'EOF'
ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIG/pl7xvpkzYVuh8fkuQVthZHGyEm6qxcF1imWw1VWS5 muse-vm-venue
EOF

EXISTS=0
if wsl.exe -l -q 2>/dev/null | tr -d '\0\r' | grep -qx "$DISTRO"; then
  EXISTS=1
fi
if [ "$REINSTALL" = "1" ] && [ "$EXISTS" = "1" ]; then
  echo "reinstall: unregistering existing distro $DISTRO (its virtual disk is deleted)..."
  wsl.exe --terminate "$DISTRO" 2>/dev/null || true
  wsl.exe --unregister "$DISTRO"
  # An unregister can leave the disk file behind; the import needs the
  # install dir free of it.
  if ls "$INSTALL_DIR"/*.vhdx >/dev/null 2>&1; then
    rm -f "$INSTALL_DIR"/*.vhdx
  fi
  EXISTS=0
fi
if [ "$EXISTS" = "0" ]; then
  if [ ! -f "$WORK/rootfs.tar.gz" ]; then
    echo "downloading base image..."
    curl -fL "$IMAGE_URL" -o "$WORK/rootfs.tar.gz"
  fi
  echo "importing distro $DISTRO into $INSTALL_DIR..."
  wsl.exe --import "$DISTRO" "$INSTALL_DIR" "$WORK/rootfs.tar.gz" --version 2
fi

# Disk bounds (spec requirement 4): sparse form so freed blocks return to
# the host, and the size cap where the installed WSL supports it. Both are
# guarded: an unsupported verb warns and the keeper's floor guard remains
# the operative bound.
wsl.exe --manage "$DISTRO" --set-sparse true 2>/dev/null \
  || echo "note: --set-sparse unsupported on this WSL; keeper floor guard carries the bound"
wsl.exe --manage "$DISTRO" --resize "$VHD_CAP" 2>/dev/null \
  || echo "note: --resize unsupported on this WSL; cap stands as the import default, floor guard carries the bound"

# Optional mesh join key: a venue-secrets.env beside this script may carry
# TS_AUTHKEY=<key>; without it the distro installs Tailscale unjoined and
# the join is the one line printed at the end.
TS_AUTHKEY=""
if [ -f "$HERE/venue-secrets.env" ]; then
  TS_AUTHKEY="$(grep -E '^TS_AUTHKEY=' "$HERE/venue-secrets.env" | head -1 | cut -d= -f2- || true)"
fi

echo "running in-distro setup..."
# The distro-side paths in this block reach wsl.exe unrewritten; the
# import and terminate calls above and below keep Git Bash's path
# translation, which their Windows-form arguments need.
STAGE=/tmp
MSYS_NO_PATHCONV=1 wsl.exe -d "$DISTRO" -u root --exec mkdir -p "$STAGE/venue-setup"
for f in setup-in-distro.sh; do
  MSYS_NO_PATHCONV=1 wsl.exe -d "$DISTRO" -u root --exec tee "$STAGE/venue-setup/$f" < "$HERE/$f" > /dev/null
done
MSYS_NO_PATHCONV=1 wsl.exe -d "$DISTRO" -u root --exec tee "$STAGE/venue.pub" < "$WORK/venue.pub" > /dev/null
MSYS_NO_PATHCONV=1 wsl.exe -d "$DISTRO" -u root --exec env TS_AUTHKEY="$TS_AUTHKEY" bash "$STAGE/venue-setup/setup-in-distro.sh" "$STAGE/venue.pub"
wsl.exe --terminate "$DISTRO"

# The keeper is a host-side act too: arm its Windows task so the
# five-minute pass runs from the Windows side from here on.
bash "$HERE/keeper.sh" --install-task || true

echo
echo "bootstrap complete. Bring the venue up with:  bash \"$HERE/venue-up.sh\""
if [ -z "$TS_AUTHKEY" ]; then
  echo "Tailscale is installed but unjoined. One-time join, inside the distro:"
  echo "  wsl -d $DISTRO -u root -- tailscale up --hostname $(hostname)-venue"
fi
