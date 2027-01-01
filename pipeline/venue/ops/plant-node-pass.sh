#!/usr/bin/env bash
# Plant the venue node's standing-pass daemon on this
# node: install the systemd unit for the given tree and
# start it. Run on the node itself, as the node's agent
# user with sudo. Usage: plant-node-pass.sh TREE_ROOT
set -euo pipefail
TREE="${1:?usage: plant-node-pass.sh TREE_ROOT}"
sed "s|@TREE@|${TREE}|g" "${TREE}/pipeline/venue/adapters/local/venue-node-pass.service.tmpl" > /tmp/venue-node-pass.service
sudo cp /tmp/venue-node-pass.service /etc/systemd/system/venue-node-pass.service
sudo systemctl daemon-reload
sudo systemctl enable --now venue-node-pass
systemctl is-active venue-node-pass
