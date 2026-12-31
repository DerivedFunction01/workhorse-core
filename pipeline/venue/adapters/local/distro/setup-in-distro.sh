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
apt-get update
apt-get install -y openssh-server sudo curl ca-certificates
if ! command -v tailscale >/dev/null 2>&1; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi

if ! id "$VENUE_USER" >/dev/null 2>&1; then
  useradd -m -s /bin/bash "$VENUE_USER"
fi
echo "$VENUE_USER ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/$VENUE_USER"
chmod 440 "/etc/sudoers.d/$VENUE_USER"

install -d -m 700 -o "$VENUE_USER" -g "$VENUE_USER" "/home/$VENUE_USER/.ssh"
install -m 600 -o "$VENUE_USER" -g "$VENUE_USER" "$PUBKEY_FILE" "/home/$VENUE_USER/.ssh/authorized_keys"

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
