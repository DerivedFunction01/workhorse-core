#!/usr/bin/env bash
# Plant the venue node's standing-pass daemon on this
# node: render the systemd unit into the tree's plant
# state and enable it by path (systemd performs the
# registration itself). Run on the node itself, as the
# node's agent user with sudo.
# Usage: plant-node-pass.sh TREE_ROOT
set -euo pipefail
TREE="${1:?usage: plant-node-pass.sh TREE_ROOT}"
PLANT="${TREE}/pipeline/venue/var/node-pass"
mkdir -p "${PLANT}"
sed "s|@TREE@|${TREE}|g" "${TREE}/pipeline/venue/adapters/local/venue-node-pass.service.tmpl" > "${PLANT}/venue-node-pass.service"
sudo systemctl enable --now "${PLANT}/venue-node-pass.service"
systemctl is-active venue-node-pass
