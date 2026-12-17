#!/usr/bin/env bash
# v1-only full gate (pnpm check, 26 legs) — Colab form of the
# local -msi gate payload: same verdicts, Colab staging. Stamped template:
# the firing seat sets BRANCH and SHA in the STAMP block per fire (the
# payload hash changes with the stamp, so repeatcheck sees a new
# fingerprint); an unstamped fire refuses at the stamp guard.
set -u
# STAMP — set per fire: the formation branch on origin and its tip SHA.
BRANCH="STAMP_REQUIRED"
SHA="STAMP_REQUIRED"
# STAMP — set per fire: the gated workload's clone URL, resolved by the
# firing seat from the untracked repos registry. No tracked file names
# a target repo, so the clone source rides the stamp, never a literal.
CLONE_URL="STAMP_REQUIRED"
DENYLIST_SHA256="b1ca960e333d0a85ea46494d0507c584c35ba10daf4730b27ca1ccc07f283a89"
OUT="$(readlink -f "${SHELL_JOB_OUT:?SHELL_JOB_OUT unset}")"
WORK="$OUT/work"
mkdir -p "$WORK"
exec > >(tee "$OUT/gate.log") 2>&1
touch "$OUT/gate-heartbeat.txt"
( while :; do sleep 60; touch "$OUT/gate-heartbeat.txt"; done ) &
HB_PID=$!
trap 'kill "$HB_PID" 2>/dev/null || true' EXIT
echo "GATE_START $(date -u +%FT%TZ) node=$(node --version 2>/dev/null || echo none)"

if [ "$BRANCH" = "STAMP_REQUIRED" ] || [ "$SHA" = "STAMP_REQUIRED" ] || [ "$CLONE_URL" = "STAMP_REQUIRED" ]; then
  echo "STAMP_MISSING branch/sha/clone-url not stamped for this fire"
  echo "GATE_RC=90"
  exit 90
fi

echo "heartbeat $(date -u +%FT%TZ) staging-toolchain"
corepack enable || { echo "TOOLCHAIN_FAIL corepack enable"; echo "GATE_RC=81"; exit 81; }
corepack prepare pnpm@10.28.2 --activate || { echo "TOOLCHAIN_FAIL corepack prepare"; echo "GATE_RC=81"; exit 81; }
pnpm --version || { echo "TOOLCHAIN_FAIL pnpm"; echo "GATE_RC=81"; exit 81; }

# Clone route: no branch transport — the v1-only repo carries no
# repos-registry entry, so the payload clones over the session's egress
# on the planted GitHub key (plant-github-key's plant: core.sshCommand +
# insteadOf in the session's global git config), the ccard-proof form.
echo "heartbeat $(date -u +%FT%TZ) clone"
if ! git config --global --get core.sshCommand > /dev/null 2>&1; then
  echo "PLANT_MISSING session carries no git plant (fire plant-github-key on this session first)"
  echo "GATE_RC=89"
  exit 89
fi
git clone --branch "$BRANCH" --single-branch "$CLONE_URL" "$WORK/tree" \
  || { echo "CLONE_FAIL ssh"; echo "GATE_RC=82"; exit 82; }
HEAD="$(git -C "$WORK/tree" rev-parse HEAD)"
echo "HEAD=$HEAD"
[ "$HEAD" = "$SHA" ] || { echo "SHA_MISMATCH want=$SHA got=$HEAD"; echo "GATE_RC=92"; exit 92; }

# Denylist plant: the kit list rides the uploads channel into the run's
# directory; it is hash-verified, planted at the clone's var/config/,
# and bound as STARTER_DENYLIST_FILE — the gate leg's resolution reads
# the env var first and refuses loudly when no list resolves.
echo "heartbeat $(date -u +%FT%TZ) plant-denylist"
DENY_SRC="${SHELL_JOB_UPLOADS:-}/denylist.txt"
[ -f "$DENY_SRC" ] || { echo "DENYLIST_UPLOAD_MISSING at $DENY_SRC"; echo "GATE_RC=86"; exit 86; }
GOT_SHA="$(sha256sum "$DENY_SRC" | cut -d' ' -f1)"
[ "$GOT_SHA" = "$DENYLIST_SHA256" ] || { echo "DENYLIST_SHA_MISMATCH want=$DENYLIST_SHA256 got=$GOT_SHA"; echo "GATE_RC=86"; exit 86; }
mkdir -p "$WORK/tree/var/config"
cp "$DENY_SRC" "$WORK/tree/var/config/denylist.txt"
export STARTER_DENYLIST_FILE="$WORK/tree/var/config/denylist.txt"
echo "DENYLIST_PLANTED sha256=$GOT_SHA file=$STARTER_DENYLIST_FILE"

echo "heartbeat $(date -u +%FT%TZ) install"
(cd "$WORK/tree" && pnpm install --frozen-lockfile) \
  || { echo "INSTALL_FAIL"; echo "GATE_RC=83"; exit 83; }

echo "heartbeat $(date -u +%FT%TZ) plant-chromium"
(cd "$WORK/tree" && npx playwright install --with-deps chromium) > "$WORK/pw-plant.log" 2>&1 \
  || { echo "PW_PLANT_FAIL"; tail -30 "$WORK/pw-plant.log"; echo "GATE_RC=88"; exit 88; }
echo "PW_PLANT_OK"

echo "heartbeat $(date -u +%FT%TZ) check"
run_check() {
  (cd "$WORK/tree" && pnpm check)
  return $?
}
run_check > "$WORK/check-first.log" 2>&1
CHECK_EXIT=$?
CHECK_REPROOF=none
if [ "$CHECK_EXIT" != "0" ]; then
  echo "heartbeat $(date -u +%FT%TZ) check-reproof"
  run_check > "$WORK/check-reproof.log" 2>&1
  CHECK_REPROOF=$?
fi
EFF="$CHECK_EXIT"
if [ "$CHECK_REPROOF" != "none" ]; then EFF="$CHECK_REPROOF"; fi
cat "$WORK/check-first.log"
if [ "$CHECK_REPROOF" != "none" ]; then
  echo "--- re-proof run ---"
  cat "$WORK/check-reproof.log"
fi
echo "CHECK_EXIT $CHECK_EXIT"
echo "CHECK_REPROOF $CHECK_REPROOF"
echo "GATE_RC=$EFF"
exit "$EFF"
