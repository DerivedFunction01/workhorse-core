#!/bin/bash
# One-command setup for a local compute venue host.
#
# Usage (from a clone of this repo):
#   pipeline/venue/adapters/local/setup.sh [--target DIR] [options]
#
# It copies the tracked template/ into the target, writes the
# instance .env + authorized_keys from the values given (prompting
# for any that are missing), creates the capped workspace image,
# installs the disk-guard cron, builds and starts the containers,
# and smokes the result. Every value can be a flag, an env var, or
# a prompt answer — the operator never edits a file by hand and
# never pastes a heredoc.
#
# The install also establishes the venue's non-readable script
# form (the owner's call over venue job scripts, whose content
# reads kept drawing execution-risk flags): the scripts it
# generates and the installing checkout's untracked venue
# script population carry no read permission from the start,
# on every install and re-run — a mode pass over an existing
# tree is a catch-up, this step is the construction. Tracked
# source is never stripped: its content stands in git, and a
# stripped tracked file breaks the checkout's own git
# machinery for any reader but root.
#
# Options:
#   --target DIR          install dir (default: $HOME/venue-host)
#   --name NAME           tailnet node name (default: agent-ubuntu;
#                         name each machine, e.g. its branding —
#                         never the tailnet's counter-suffixed name)
#   --oauth-client-id ID      tailnet OAuth client id (or env
#                             TS_OAUTH_CLIENT_ID)
#   --oauth-client-secret S   tailnet OAuth client secret (or env
#                             TS_OAUTH_CLIENT_SECRET)
#   --tag TAG             tag the minted join keys carry (or env
#                         TS_TAG; default tag:venue-<name>)
#   --cpus N              workspace CPU cap      (default 4)
#   --mem SIZE            workspace memory cap   (default 8g)
#   --pids N              workspace pids cap     (default 4096)
#   --workspace-gb N      workspace image size   (default 96)
#   --total-gb N          total disk budget      (default 128)
#   --authorized-key KEY  one SSH public key line for authorized_keys
#   --github-key-file F   private key file for GitHub clones from
#                         inside the container; copied into the
#                         instance at mode 600 and planted by the
#                         entrypoint on every start (preserved on
#                         re-runs, like the OAuth pair)
#   --skip-mount          do not create/mount the workspace image
#   --skip-docker         generate files only; do not build or start
#   --yes                 never prompt (missing authkey is an error)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEMPLATE="$HERE/template"

# Argument surface, declared once and parsed by the
# unified argv contract's bash adapter (contract home:
# pipeline/platform/argv.py; adapter: argv.sh in the
# same home). This script executes from inside a
# checkout (its usage form), so the adapter resolves
# from the script's own location — no Python dependency
# is taken. Both --flag value and --flag=value are the
# same flag; an unknown flag or a value flag missing
# its value is a usage refusal (exit 2); --help prints
# the usage generated from this declaration.
. "$HERE/../../../platform/argv.sh"
argv_tool setup.sh "One-command setup for a local compute venue host."
argv_global_flag target value "default=${HOME}/venue-host"
argv_global_flag name value
argv_global_flag oauth-client-id value
argv_global_flag oauth-client-secret value
argv_global_flag tag value
argv_global_flag cpus value default=4
argv_global_flag mem value default=8g
argv_global_flag pids value default=4096
argv_global_flag workspace-gb value default=96
argv_global_flag total-gb value default=128
argv_global_flag authorized-key value
argv_global_flag github-key-file value
argv_global_flag skip-mount bool
argv_global_flag skip-docker bool
argv_global_flag yes bool
argv_parse "$@" || exit 2
[ "$ARGV_HELP" = 1 ] && exit 0

TARGET="${ARGV_FLAGS[target]}"
VENUE_NAME="${TS_HOSTNAME:-}"
[ -n "${ARGV_PRESENT[name]:-}" ] && VENUE_NAME="${ARGV_FLAGS[name]}"
OAUTH_ID="${TS_OAUTH_CLIENT_ID:-}"
[ -n "${ARGV_PRESENT[oauth-client-id]:-}" ] && OAUTH_ID="${ARGV_FLAGS[oauth-client-id]}"
OAUTH_SECRET="${TS_OAUTH_CLIENT_SECRET:-}"
[ -n "${ARGV_PRESENT[oauth-client-secret]:-}" ] && OAUTH_SECRET="${ARGV_FLAGS[oauth-client-secret]}"
DEVICE_TAG="${TS_TAG:-}"
[ -n "${ARGV_PRESENT[tag]:-}" ] && DEVICE_TAG="${ARGV_FLAGS[tag]}"
CPUS="${ARGV_FLAGS[cpus]}"; MEM="${ARGV_FLAGS[mem]}"; PIDS="${ARGV_FLAGS[pids]}"
WORKSPACE_GB="${ARGV_FLAGS[workspace-gb]}"; TOTAL_GB="${ARGV_FLAGS[total-gb]}"
AUTH_KEY_LINE="${ARGV_FLAGS[authorized-key]}"
GH_KEY_FILE="${ARGV_FLAGS[github-key-file]}"
SKIP_MOUNT=0; [ "${ARGV_FLAGS[skip-mount]}" = true ] && SKIP_MOUNT=1
SKIP_DOCKER=0; [ "${ARGV_FLAGS[skip-docker]}" = true ] && SKIP_DOCKER=1
ASSUME_YES=0; [ "${ARGV_FLAGS[yes]}" = true ] && ASSUME_YES=1

prompt() { # prompt VAR "label" [silent]
  local var="$1" label="$2" silent="${3:-}"
  [ -n "${!var}" ] && return 0
  [ "$ASSUME_YES" = 1 ] && { echo "missing value: $label (and --yes given)" >&2; exit 2; }
  if [ -n "$silent" ]; then read -rsp "$label: " "$var"; echo; else read -rp "$label: " "$var"; fi
}

# Preserve an existing .env OAuth pair on re-runs (credential
# rotation is explicit flags, never a side effect of re-running
# setup). The sidecar's bootstrap mints its join keys from this
# pair; no reusable auth key is planted any more.
if [ -f "$TARGET/.env" ]; then
  [ -z "$OAUTH_ID" ] && OAUTH_ID=$(grep -oP '^TS_OAUTH_CLIENT_ID=\K.+' "$TARGET/.env" || true)
  [ -z "$OAUTH_SECRET" ] && OAUTH_SECRET=$(grep -oP '^TS_OAUTH_CLIENT_SECRET=\K.+' "$TARGET/.env" || true)
  [ -z "$DEVICE_TAG" ] && DEVICE_TAG=$(grep -oP '^TS_TAG=\K.+' "$TARGET/.env" || true)
fi
# Same preservation for the node name: a re-run keeps the name the
# instance registered with; renaming is an explicit --name.
if [ -z "$VENUE_NAME" ] && [ -f "$TARGET/.env" ]; then
  VENUE_NAME=$(grep -oP '^TS_HOSTNAME=\K.+' "$TARGET/.env" || true)
fi
[ -n "$VENUE_NAME" ] || VENUE_NAME=agent-ubuntu
[ -n "$DEVICE_TAG" ] || DEVICE_TAG="tag:venue-$VENUE_NAME"
prompt OAUTH_ID "Tailscale OAuth client id (this venue's trust credential)"
prompt OAUTH_SECRET "Tailscale OAuth client secret" silent
[ -n "$OAUTH_ID" ] && [ -n "$OAUTH_SECRET" ] || { echo "no OAuth pair given" >&2; exit 2; }
if [ -z "$AUTH_KEY_LINE" ] && [ ! -f "$TARGET/authorized_keys" ]; then
  prompt AUTH_KEY_LINE "SSH public key for the connecting agent (ssh-ed25519 ...)"
fi

echo "==> target $TARGET (name=$VENUE_NAME tag=$DEVICE_TAG cpus=$CPUS mem=$MEM workspace=${WORKSPACE_GB}G total=${TOTAL_GB}G)"
mkdir -p "$TARGET/workspace"
for f in Dockerfile Dockerfile.tailscale docker-compose.yml entrypoint.sh entrypoint-tailscale.sh tailnet_bootstrap.py disk-guard.sh runs-guard.sh cache-guard.sh host-trim-keeper.sh .dockerignore .gitignore crontab.example known_hosts_venue; do
  cp "$TEMPLATE/$f" "$TARGET/$f"
done
chmod +x "$TARGET/entrypoint.sh" "$TARGET/entrypoint-tailscale.sh" "$TARGET/disk-guard.sh" "$TARGET/host-trim-keeper.sh" "$TARGET/cache-guard.sh"
# Non-readable form for the generated scripts: no read bit for
# anyone. Their consumers are unaffected — the image build and
# the in-image entrypoint run as root, and the disk guard's cron
# installs in root's crontab below for the same reason.
chmod a-r "$TARGET/disk-guard.sh"
# The entrypoint is the build's input, not a guarded
# script: the docker CLI streams the build context as the
# invoking user, so an unreadable entrypoint ships 0-byte
# into the image and the container exit-0-loops. cp onto
# an existing target keeps the target's mode, so a re-run
# over an instance an older setup stripped would carry
# the poison forward under the cured chmod alone — the
# read bit is restored explicitly on every run.
chmod u+r "$TARGET/entrypoint.sh"
# The tailscale build's inputs carry the same rule: the
# wrapper and the bootstrap are streamed by the docker CLI
# as the invoking user, so their read bit stands too.
chmod u+r "$TARGET/entrypoint-tailscale.sh" "$TARGET/tailnet_bootstrap.py"

# The container backend's data file, where the backend keeps
# one outside the instance folder (the WSL / Docker Desktop
# backend: docker_data.vhdx under the Windows profile, reached
# through the /mnt/c mount). The disk guard's estate measure
# includes it (DISK_GUARD_VHDX); on backends with no such file
# the seam stays unwritten and the folder measure stands.
VHDX_PATH=""
for candidate in "/mnt/c/Users"/*/AppData/Local/Docker/wsl/disk/docker_data.vhdx; do
  if [ -f "$candidate" ]; then
    VHDX_PATH="$candidate"
    break
  fi
done

# Instance files: .env is the only place the key and limits live.
{
  echo "TS_OAUTH_CLIENT_ID=$OAUTH_ID"
  echo "TS_OAUTH_CLIENT_SECRET=$OAUTH_SECRET"
  echo "TS_TAG=$DEVICE_TAG"
  echo "TS_HOSTNAME=$VENUE_NAME"
  echo "COMPUTE_MEM=$MEM"
  echo "COMPUTE_CPUS=$CPUS"
  echo "COMPUTE_PIDS=$PIDS"
  echo "DISK_WARN_GB=$((TOTAL_GB - 8))"
  echo "DISK_STOP_GB=$TOTAL_GB"
  [ -n "$VHDX_PATH" ] && echo "DISK_GUARD_VHDX=$VHDX_PATH"
  echo "TRIM_TRIGGER_GB=$((TOTAL_GB - 8))"
} > "$TARGET/.env"
chmod 600 "$TARGET/.env"
[ -n "$AUTH_KEY_LINE" ] && printf '%s\n' "$AUTH_KEY_LINE" > "$TARGET/authorized_keys"
# The GitHub clone key is instance state beside authorized_keys:
# given once via --github-key-file, preserved on re-runs (setup
# never removes it), and planted into the container by the
# entrypoint on every start.
if [ -n "$GH_KEY_FILE" ]; then
  cp "$GH_KEY_FILE" "$TARGET/id_venue"
  chmod 600 "$TARGET/id_venue"
fi
if [ ! -f "$TARGET/id_venue" ] || [ ! -s "$TARGET/id_venue" ]; then
  # Formation refuses on a plant-less instance (C11/C5):
  # a warning here shipped a container whose every clone
  # failed on host-key verification (the venue-trim
  # exit-127 chain). The plant must stand — a regular,
  # non-empty file, never the directory a bind mount
  # auto-creates at the same path — before formation
  # proceeds; supply it once via --github-key-file.
  echo "setup refused: id_venue plant does not stand target=$TARGET supply_once=--github-key-file" >&2
  exit 1
fi

# Non-readable form for the installing checkout's own venue
# script population — the adapters' job trees and the venue
# bin: UNTRACKED script files (by suffix, or extensionless
# with a shebang) lose every read bit. Tracked files are
# never stripped: they are the repo's source form, their
# content stands in git by design, and a stripped tracked
# file breaks the checkout's own git machinery for any
# reader but root (a merge's stash dies on a script it
# cannot open). The untracked population is the authored
# mass the form exists for — on a fresh clone it is empty
# and the step strips nothing; every re-run strips what
# has been authored since. The template/ sources and this
# script stay readable — they are the install source, and
# a re-run must be able to read them; the copies an install
# generates are what the form binds (above). Idempotent.
VENUE_TREE="$(cd "$HERE/../.." && pwd)"
REPO_ROOT="$(cd "$HERE/../../../.." && pwd)"
TRACKED_LIST="$(mktemp)"
git -C "$REPO_ROOT" ls-files -- \
  "pipeline/venue/adapters/local/jobs" \
  "pipeline/venue/adapters/colab/jobs" \
  "pipeline/venue/bin" 2>/dev/null | sort > "$TRACKED_LIST"
POPULATION=0
while IFS= read -r -d '' f; do
  case "$f" in
    *.sh|*.py) : ;;
    *.*) continue ;;
    *) head -c 2 "$f" 2>/dev/null | grep -q '^#!' || continue ;;
  esac
  REL="${f#"$REPO_ROOT"/}"
  grep -qxF "$REL" "$TRACKED_LIST" && continue
  if [ -n "$(stat -c %a "$f" 2>/dev/null)" ] && [ $((0$(stat -c %a "$f") & 0444)) != 0 ]; then
    chmod a-r "$f" && POPULATION=$((POPULATION + 1))
  fi
done < <(find "$VENUE_TREE/adapters/local/jobs" "$VENUE_TREE/adapters/colab/jobs" "$VENUE_TREE/bin" -type f -print0 2>/dev/null)
rm -f "$TRACKED_LIST"
echo "==> non-readable form: $POPULATION untracked checkout script files stripped, plus the instance scripts"
# Workspace hard cap: fixed-size ext4 image, loop-mounted.
if [ "$SKIP_MOUNT" = 0 ]; then
  if mountpoint -q "$TARGET/workspace"; then
    echo "==> workspace already mounted"
  else
    [ -f "$TARGET/workspace.img" ] || { truncate -s "${WORKSPACE_GB}G" "$TARGET/workspace.img"; mkfs.ext4 -q "$TARGET/workspace.img"; }
    sudo mount -o loop "$TARGET/workspace.img" "$TARGET/workspace"
    sudo chown "$USER:$USER" "$TARGET/workspace"
    grep -q "$TARGET/workspace.img" /etc/fstab 2>/dev/null || \
      echo "$TARGET/workspace.img $TARGET/workspace ext4 loop,defaults 0 0" | sudo tee -a /etc/fstab >/dev/null
  fi
fi

# Disk guard cron (idempotent: replaces any prior disk-guard line).
# The guard needs a cron binary: install the package when missing
# rather than silently skipping the guard.
if ! command -v crontab >/dev/null 2>&1 && command -v apt-get >/dev/null 2>&1; then
  echo "==> installing cron"
  sudo apt-get install -y cron || true
fi
# No crontab means no guard cadence: formation refuses
# rather than completing with the estate's backstop
# uninstalled — a venue formed without its disk guard
# is the state the guard exists to prevent.
if ! command -v crontab >/dev/null 2>&1; then
  echo "setup refused: no crontab available; disk-guard cron cannot be installed" >&2
  exit 1
fi
if command -v crontab >/dev/null 2>&1; then
  # The guard script carries no read permission (the
  # non-readable form above), so its cron lives in root's
  # crontab: root's interpreter reads it regardless of the
  # bits, and the guard's own acts (measuring the instance,
  # stopping its container) are root acts already. Root
  # here means this user is root, or holds passwordless
  # sudo. Without either, the guard falls back to the user
  # crontab and keeps owner-read so its interpreter can
  # read it — the install names that fallback rather than
  # shipping a guard that cannot run.
  CRONTAB=(crontab)
  ROOTCRON=0
  if [ "$(id -u)" = "0" ]; then
    ROOTCRON=1
  elif sudo -n true 2>/dev/null; then
    CRONTAB=(sudo crontab)
    ROOTCRON=1
  fi
  if [ "$ROOTCRON" = "0" ]; then
    echo "warning: root_crontab=absent disk_guard=user-crontab" >&2
    chmod u+r "$TARGET/disk-guard.sh"
  fi
  # One trim loop per estate (owner ruling): the trim
  # lives in host-trim.sh on the Windows side; this cron
  # installs the disk guard only, and strips any trim
  # line an earlier install left behind.
  CLONE_ROOT="$(cd "$HERE/../../../.." && pwd)"
  ("${CRONTAB[@]}" -l 2>/dev/null | grep -v disk-guard | grep -v trim-vhdx | grep -v reset-kit | grep -v host-trim-keeper | grep -v cache-guard || true; echo "*/15 * * * *  $TARGET/disk-guard.sh"; echo "23 * * * *  $HOME/reset-kit-$VENUE_NAME/reset.sh"; echo "*/15 * * * *  $TARGET/host-trim-keeper.sh $CLONE_ROOT"; echo "@reboot  $TARGET/host-trim-keeper.sh $CLONE_ROOT"; echo "*/15 * * * *  $TARGET/cache-guard.sh") | "${CRONTAB[@]}" -
  echo "==> disk-guard + reset-kit + host-trim-keeper + cache-guard cron installed (${CRONTAB[*]})"
fi

# The build pulls public images only, and a credential-store
# entry naming a helper that cannot execute in this distro —
# Docker Desktop's .exe, planted in the docker config by its
# WSL integration — breaks every pull. Drop desktop-helper
# store references; a working in-distro helper is untouched,
# and no pull here needs credentials.
DOCKER_CFG="${DOCKER_CONFIG:-$HOME/.docker}/config.json"
if [ -f "$DOCKER_CFG" ] && grep -q 'desktop' "$DOCKER_CFG" && command -v python3 >/dev/null 2>&1; then
  python3 -c '
import json, sys
p = sys.argv[1]
try:
    with open(p) as fh:
        d = json.load(fh)
except Exception:
    sys.exit(0)
changed = False
if "desktop" in str(d.get("credsStore", "")):
    d.pop("credsStore"); changed = True
helpers = d.get("credHelpers")
if isinstance(helpers, dict):
    for reg in [k for k, v in helpers.items() if "desktop" in str(v)]:
        helpers.pop(reg); changed = True
if changed:
    with open(p, "w") as fh:
        json.dump(d, fh, indent=2)
    print("==> removed Docker Desktop credential-store entries")
' "$DOCKER_CFG"
fi

# Reset kit (owner ruling, settled 2026-12-07): the
# hard reset removes this target entire, so its
# machinery stands outside it — a kit in the
# per-venue reset-kit directory holding a runnable snapshot of
# this install (setup.sh + template + argv.sh in
# their repo layout), the recorded values, and the
# plant secrets at mode 600. Every file lands by
# temp + rename (a reset re-running setup refreshes
# the kit beneath its own running script), and the
# owner's kit state — reset.conf's cadence, the
# stamp, the log — is preserved across refreshes.
KIT="$HOME/reset-kit-$VENUE_NAME"
KIT_LOCAL="$KIT/repo/pipeline/venue/adapters/local"
mkdir -p "$KIT_LOCAL" "$KIT/repo/pipeline/platform"
kit_put() { # kit_put SRC DEST
  local tmp="$2.kit-tmp"
  cp "$1" "$tmp" && mv "$tmp" "$2"
}
kit_put "$HERE/setup.sh" "$KIT_LOCAL/setup.sh"
mkdir -p "$KIT_LOCAL/template"
for f in "$TEMPLATE"/*; do
  [ -f "$f" ] && kit_put "$f" "$KIT_LOCAL/template/$(basename "$f")"
done
kit_put "$HERE/../../../platform/argv.sh" "$KIT/repo/pipeline/platform/argv.sh"
kit_put "$TEMPLATE/reset.sh" "$KIT/reset.sh"
chmod +x "$KIT/reset.sh" "$KIT_LOCAL/setup.sh"
{
  printf 'TARGET=%q\n' "$TARGET"
  printf 'VENUE_NAME=%q\n' "$VENUE_NAME"
  printf 'CPUS=%q\n' "$CPUS"
  printf 'MEM=%q\n' "$MEM"
  printf 'PIDS=%q\n' "$PIDS"
  printf 'WORKSPACE_GB=%q\n' "$WORKSPACE_GB"
  printf 'TOTAL_GB=%q\n' "$TOTAL_GB"
} > "$KIT/values.env.kit-tmp" && mv "$KIT/values.env.kit-tmp" "$KIT/values.env"
printf 'TS_OAUTH_CLIENT_ID=%s\nTS_OAUTH_CLIENT_SECRET=%s\nTS_TAG=%s\nTS_HOSTNAME=%s\n' "$OAUTH_ID" "$OAUTH_SECRET" "$DEVICE_TAG" "$VENUE_NAME" > "$KIT/.env.kit-tmp" && mv "$KIT/.env.kit-tmp" "$KIT/.env"
[ -f "$TARGET/authorized_keys" ] && kit_put "$TARGET/authorized_keys" "$KIT/authorized_keys"
if [ -n "$GH_KEY_FILE" ] && [ -f "$GH_KEY_FILE" ]; then
  kit_put "$GH_KEY_FILE" "$KIT/id_venue"
elif [ -f "$TARGET/id_venue" ]; then
  kit_put "$TARGET/id_venue" "$KIT/id_venue"
fi
chmod 600 "$KIT/.env" "$KIT/authorized_keys" 2>/dev/null || true
[ -f "$KIT/id_venue" ] && chmod 600 "$KIT/id_venue"
if [ ! -f "$KIT/reset.conf" ]; then
  {
    echo '# The hard-reset cadence in days (owner ruling, 2026-12-07).'
    echo '# The discipline stands armed at the stated value; the owner'
    echo '# edits this file to change the cadence or stand it down.'
    echo 'RESET_EVERY_DAYS=3'
  } > "$KIT/reset.conf"
fi
echo "==> reset kit planted at $KIT"

if [ "$SKIP_DOCKER" = 1 ]; then
  echo "==> files generated (--skip-docker); start with: (cd $TARGET && docker compose up -d --build)"
  exit 0
fi

echo "==> building and starting"
(cd "$TARGET" && docker compose up -d --build && docker compose ps)

# The offline-recovery plant: the stack's images, saved
# as archives in the instance cache — which stands in
# the instance dir on the distro disk, a surface the
# Docker data disk's purge cannot reach. A purge
# recovery loads these instead of pulling or building:
# zero image/build network fetches. Refreshed here, on
# every setup run that builds; the reset kit carries
# copies (below), so a kit reset is equally offline.
echo "==> planting offline-recovery image archives"
mkdir -p "$TARGET/cache"
: > "$TARGET/cache/manifest.kit-tmp"
CACHE_SAVE_FAILED=0
while IFS= read -r img; do
  [ -n "$img" ] || continue
  fname=$(printf '%s' "$img" | tr '/:' '__')
  if (cd "$TARGET" && docker save "$img" -o "cache/$fname.tar.tmp" && mv "cache/$fname.tar.tmp" "cache/$fname.tar"); then
    iid=$(docker image inspect --format '{{.Id}}' "$img" 2>/dev/null || echo unknown)
    printf 'image=%s archive=%s id=%s saved_at=%s\n' "$img" "$fname.tar" "$iid" "$(date -u +%FT%TZ)" >> "$TARGET/cache/manifest.kit-tmp"
    echo "    saved $img -> cache/$fname.tar"
  else
    echo "docker save failed for $img; the offline-recovery plant is incomplete" >&2
    CACHE_SAVE_FAILED=1
  fi
done < <(cd "$TARGET" && docker compose config --images)
mv "$TARGET/cache/manifest.kit-tmp" "$TARGET/cache/manifest"
# Formation refuses on an incomplete cache plant (C5):
# a purge recovery loads these archives instead of the
# network, so a plant that does not stand — a failed
# save, an empty manifest, no archive on disk — is a
# formation failure here, not a discovery at purge time
# (the earlier formation that predated its save leg read as
# a drill pass with an empty cache).
if [ "$CACHE_SAVE_FAILED" = 1 ] || ! grep -q '^image=' "$TARGET/cache/manifest" || ! ls "$TARGET"/cache/*.tar >/dev/null 2>&1; then
  echo "setup refused: offline-recovery cache plant does not stand target=$TARGET/cache" >&2
  exit 1
fi
if [ -d "$KIT" ]; then
  mkdir -p "$KIT/cache"
  for f in "$TARGET/cache"/*.tar "$TARGET/cache/manifest"; do
    [ -f "$f" ] && kit_put "$f" "$KIT/cache/$(basename "$f")"
  done
  echo "==> reset kit carries the image archives"
fi
echo "==> tailscale status"
docker exec agent-tailscale tailscale status || true
echo "==> toolchain smoke"
docker exec venue-host bash -lc 'python3 --version; node --version; uv --version; git --version; fd --version; sqlite3 --version; df -h /workspace /tmp | grep -v Filesystem; cat /sys/fs/cgroup/cpu.max; cat /sys/fs/cgroup/memory.max'
# The trim loop's lifecycle is machinery end-to-end
# (owner ruling, 2026-12-13): formation arms it here,
# through the keeper's forced form — the same act the
# keeper's cron repeats whenever the loop's state face
# goes stale — and no standing start/stop duty remains
# for the owner. A failed arm fails formation: a venue
# formed with its trim loop unarmed is the state the
# loop exists to prevent, and the keeper's cadence is
# the retry for a loop that dies later, not a
# substitute for the formation arm.
CLONE_ROOT="$(cd "$HERE/../../../.." && pwd)"
if KEEPER_FORCE=1 bash "$TARGET/host-trim-keeper.sh" "$CLONE_ROOT" --force; then
  echo "==> host-trim loop armed (keeper, $CLONE_ROOT)"
else
  echo "setup refused: host-trim arm failed at formation target=$TARGET" >&2
  exit 1
fi

echo "==> done: venue is up at $VENUE_NAME on the tailnet"
