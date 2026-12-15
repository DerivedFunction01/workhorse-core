#!/usr/bin/env bash
# v1-only e2e plant probe: plant the browser face on a fresh Colab
# session (pnpm activation; Playwright + Chromium) and prove the plant
# with a headless Chromium specimen against production. Plant and
# proof only; no programme payload rides this job.
set -u
OUT="$(readlink -f "${SHELL_JOB_OUT:?SHELL_JOB_OUT unset}")"
WORK="$OUT/work"
mkdir -p "$WORK"
LOG="$OUT/probe-run.log"
: > "$LOG"
say() { echo "$@" | tee -a "$LOG"; }
progress() { echo "$1" >> "$OUT/probe-progress.jsonl"; }

heartbeat() {
  while true; do
    printf '%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
      > "$OUT/probe-heartbeat.txt.tmp" \
      && mv "$OUT/probe-heartbeat.txt.tmp" "$OUT/probe-heartbeat.txt"
    sleep 60
  done
}
heartbeat &
HB_PID=$!
trap 'kill $HB_PID 2>/dev/null' EXIT

finish() {
  local rc="$1"
  printf '{"completed_units": 1, "exit_code": %s}\n' "$rc" \
    > "$OUT/checkpoint.json"
  exit "$rc"
}

say "PLANT_BEGIN node=$(node --version 2>/dev/null || echo absent)"
progress '{"phase": "plant", "leg": "pnpm"}'
if corepack enable >>"$LOG" 2>&1 \
  && corepack prepare pnpm@latest --activate >>"$LOG" 2>&1; then
  say "PNPM_OK version=$(pnpm --version 2>/dev/null || echo unknown)"
else
  say "PNPM_RED corepack activation failed"
  finish 2
fi

progress '{"phase": "plant", "leg": "playwright-package"}'
cd "$WORK" || finish 2
npm init -y >>"$LOG" 2>&1
if npm install playwright >>"$LOG" 2>&1; then
  say "PLAYWRIGHT_PKG_OK"
else
  say "PLAYWRIGHT_PKG_RED npm install failed"
  finish 2
fi

progress '{"phase": "plant", "leg": "chromium"}'
if npx playwright install --with-deps chromium >>"$LOG" 2>&1; then
  say "CHROMIUM_OK"
else
  say "CHROMIUM_RED playwright install failed"
  finish 2
fi

progress '{"phase": "specimen"}'
export SPECIMEN_OUT="$OUT/specimen.json"
cp "$OUT/../v1only-plant-probe-20261214/specimen.mjs" "$WORK/specimen.mjs" \
  2>/dev/null || cp "$(dirname "$0")/specimen.mjs" "$WORK/specimen.mjs" \
  2>/dev/null || true
if [ ! -f "$WORK/specimen.mjs" ]; then
  SPEC_SRC="$(find /content -name specimen.mjs -path '*plant-probe*' 2>/dev/null | head -1)"
  [ -n "$SPEC_SRC" ] && cp "$SPEC_SRC" "$WORK/specimen.mjs"
fi
if node "$WORK/specimen.mjs" >>"$LOG" 2>&1; then
  say "SPECIMEN_OK"
else
  say "SPECIMEN_RED specimen drive failed"
  finish 2
fi
say "PLANT_DONE"
finish 0
