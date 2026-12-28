#!/bin/bash
# Clean shell specimens for the perf-shapes leg.
newest="$(find "$tree" -printf '%T@\n' | awk '{ if ($1 > m) m = $1 } END { print m }')"
all_heads="$(timeout 60 git ls-remote --heads "$url")"
head_sha="$(timeout 15 $GIT -C "$tree" rev-parse HEAD)"
echo "act=trim repo=$slug tree=$t" >>"$LEDGER_FILE"
