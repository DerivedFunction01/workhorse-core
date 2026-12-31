#!/usr/bin/env bash
# setup-in-distro.sh — runs once inside the venue distro as root (bootstrap
# drives it). Builds the venue form of spec 2026-12-31 form (a): the venue
# user, key-only sshd under systemd, the Tailscale client as the distro's
# own mesh node, the keeper, and the job slice. Idempotent.
set -euo pipefail

VENUE_USER="${VENUE_USER:-agent}"
WORKSPACE="${VENUE_WORKSPACE:-/workspace}"
PUBKEY_FILE="${1:-/tmp/venue.pub}"
TS_AUTHKEY="${TS_AUTHKEY:-}"

export DEBIAN_FRONTEND=noninteractive
# The job toolset, carried over from the retired image's install set: job
# payloads assume git, the Python build chain, ripgrep, sqlite3, the
# Chromium libraries for the browser legs, Node 22 with Corepack, and uv
# on PATH. A rebuild that drops any of it fails legs on missing tools.
apt-get update
apt-get install -y --no-install-recommends \
  git openssh-client openssh-server \
  curl wget ca-certificates gnupg sudo cron \
  ripgrep fd-find jq tree file less nano vim-tiny tmux \
  procps psmisc iproute2 iputils-ping dnsutils netcat-openbsd \
  unzip zip rsync sqlite3 locales tzdata time \
  build-essential pkg-config python3 python3-dev python3-pip python3-venv \
  libffi-dev libssl-dev libsqlite3-dev zlib1g-dev libbz2-dev \
  libreadline-dev liblzma-dev \
  libnss3 libnspr4 libglib2.0-0 libdbus-1-3 libatk1.0-0 libatk-bridge2.0-0 \
  libcups2 libdrm2 libxkbcommon0 libxcomposite1 libxdamage1 libxfixes3 \
  libxrandr2 libgbm1 libasound2t64 libpango-1.0-0 libcairo2 xvfb
ln -sf "$(command -v fdfind)" /usr/local/bin/fd
if ! command -v node >/dev/null 2>&1; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | bash -
  apt-get install -y --no-install-recommends nodejs
fi
corepack enable || true
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
fi
git config --system init.defaultBranch main
git config --system --add safe.directory '*'
if ! command -v tailscale >/dev/null 2>&1; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi

if ! id "$VENUE_USER" >/dev/null 2>&1; then
  useradd -m -s /bin/bash "$VENUE_USER"
fi
echo "$VENUE_USER ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/$VENUE_USER"
chmod 440 "/etc/sudoers.d/$VENUE_USER"

install -d -m 700 -o "$VENUE_USER" -g "$VENUE_USER" "/home/$VENUE_USER/.ssh"
# A maintenance re-run may pass the standing authorized_keys as the key
# source; installing a file onto itself fails and would abort the run.
if [ ! "$PUBKEY_FILE" -ef "/home/$VENUE_USER/.ssh/authorized_keys" ]; then
  install -m 600 -o "$VENUE_USER" -g "$VENUE_USER" "$PUBKEY_FILE" "/home/$VENUE_USER/.ssh/authorized_keys"
fi

cat > /etc/ssh/sshd_config.d/venue.conf <<'EOF'
PasswordAuthentication no
PubkeyAuthentication yes
PermitRootLogin no
EOF
ssh-keygen -A
systemctl enable ssh

cat > /etc/wsl.conf <<EOF
[boot]
systemd=true
[user]
default=$VENUE_USER
EOF

install -d -m 755 -o "$VENUE_USER" -g "$VENUE_USER" "$WORKSPACE" "$WORKSPACE/runs" "$WORKSPACE/keeper"

# The job slice: the resource bound of spec requirement 5. The runner-side
# launch under this slice is the adapter follow-up named in the spec.
cat > /etc/systemd/system/venue.slice <<'EOF'
[Unit]
Description=Venue job slice
Before=slices.target
[Slice]
CPUAccounting=true
CPUQuota=300%
MemoryAccounting=true
MemoryMax=24G
EOF

HERE="$(cd "$(dirname "$0")" && pwd)"
install -m 755 "$HERE/keeper.sh" /usr/local/bin/venue-keeper
cat > /etc/systemd/system/venue-keeper.service <<'EOF'
[Unit]
Description=Venue keeper: disk guard, reclaim, service watch
After=network.target
[Service]
Type=oneshot
ExecStart=/usr/local/bin/venue-keeper
EOF
cat > /etc/systemd/system/venue-keeper.timer <<'EOF'
[Unit]
Description=Run the venue keeper every five minutes
[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
[Install]
WantedBy=timers.target
EOF
# The first boot of an imported distro runs without systemd (the wsl.conf
# above takes effect on the next boot), so enable is the act here and any
# live-service verb is best-effort: venue-up's boot under systemd is what
# starts ssh, tailscaled, and the keeper timer.
systemctl daemon-reload || true
systemctl enable venue-keeper.timer tailscaled
systemctl start tailscaled || true
if [ -n "$TS_AUTHKEY" ]; then
  tailscale up --authkey "$TS_AUTHKEY" --hostname "$(hostname)-venue" --accept-routes=false || true
fi
echo "in-distro setup complete: user=$VENUE_USER workspace=$WORKSPACE"
