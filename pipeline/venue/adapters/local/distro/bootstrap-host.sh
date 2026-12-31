#!/usr/bin/env bash
# bootstrap-host.sh — the one-time host act for the dedicated venue distro
# (spec 2026-12-31, form (a), setup steps 1-3). Run once in Git Bash on the
# host, from this folder. Creates the distro as its own instance with a
# capped, sparse virtual disk, plants the venue key, and runs the in-distro
# setup. Idempotent: an existing distro skips the import and re-runs setup.
# After it completes, venue-up.sh is the only startup act the venue needs.
set -euo pipefail

DISTRO="${VENUE_DISTRO:-venue-ubuntu}"
INSTALL_DIR="${VENUE_INSTALL_DIR:-$HOME/venue-distro}"
VHD_CAP="${VENUE_VHD_CAP_GB:-64G}"
IMAGE_URL="${VENUE_IMAGE_URL:-https://cloud-images.ubuntu.com/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz}"
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$HERE/.bootstrap-work"
mkdir -p "$WORK" "$INSTALL_DIR"

# The venue public key (public material; the private half never leaves the
# VM's key store).
cat > "$WORK/venue.pub" <<'EOF'
ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIG/pl7xvpkzYVuh8fkuQVthZHGyEm6qxcF1imWw1VWS5 muse-vm-venue
EOF

if ! wsl.exe -l -q 2>/dev/null | tr -d '\0\r' | grep -qx "$DISTRO"; then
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
wsl.exe -d "$DISTRO" -u root --exec mkdir -p /tmp/venue-setup
for f in setup-in-distro.sh keeper.sh; do
  wsl.exe -d "$DISTRO" -u root --exec tee "/tmp/venue-setup/$f" < "$HERE/$f" > /dev/null
done
wsl.exe -d "$DISTRO" -u root --exec tee /tmp/venue.pub < "$WORK/venue.pub" > /dev/null
wsl.exe -d "$DISTRO" -u root --exec env TS_AUTHKEY="$TS_AUTHKEY" bash /tmp/venue-setup/setup-in-distro.sh /tmp/venue.pub
wsl.exe --terminate "$DISTRO"

echo
echo "bootstrap complete. Bring the venue up with:  bash \"$HERE/venue-up.sh\""
if [ -z "$TS_AUTHKEY" ]; then
  echo "Tailscale is installed but unjoined. One-time join, inside the distro:"
  echo "  wsl -d $DISTRO -u root -- tailscale up --hostname $(hostname)-venue"
fi
