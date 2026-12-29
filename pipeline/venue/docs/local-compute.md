# Local compute venue — operator's own machine

Findings first: a local machine joins as a venue through the
overlay network + SSH into a workspace container only. The container is the isolation boundary:
disk, temp files, CPU and memory are capped there, and the host
filesystem outside one mounted workspace folder is not visible.

Template: `../adapters/local/template/` — copy the whole folder to the
host (e.g. `$HOME/venue-host/` in WSL), fill it in, `docker compose up -d`.

## Architecture

- Two services, one network namespace: `tailscale` (sidecar, owns the
  venue's tailnet identity — its name, set at setup) and `ubuntu`
  (workspace, `network_mode: service:tailscale`).
- SSH terminates in the `ubuntu` service. Do not use Tailscale SSH
  (`TS_EXTRA_ARGS=--ssh`): it terminates in the sidecar container,
  which has no workspace, tools, or mounted code.
- The connecting agent VM is tailnet client-only: outbound TCP only,
  through its runtime proxy (port 3130). No inbound, no ping/UDP test
  exists — an SSH banner read through the proxy is the reachability test.
- First tunnel request to an exact tailnet IP/name needs the operator's
  approval; it then covers other TCP ports on that same address. Keep
  using one address form.
- The funnel route is the second transport form for when the proxy's
  tailnet leg fails: the host publishes the venue SSH endpoint at its
  public ts.net name and the VM dials it through the proxy's general
  route. `funnel-transport.md` carries its setup and rules.

## Venue character (for runner registration)

- Venue kind: `local`. A node's identity (hostname, tailnet
  address, host machine) is instance state, recorded in the
  untracked `adapters/local/instance/` folder; the template's
  example node name is `agent-ubuntu`.
- **No budget.** A local machine prices nothing: no rate, no daily
  or monthly cap, no spend segments. Registration must carry the
  venue with null/zero pricing — a fabricated rate or cap is a
  defect, and budget checks must never gate its use.
- **Availability is the host's power state.** The venue exists when
  the computer is on and its containers are up; a shutdown host is
  simply unavailable — a probe failure, never an error, a spend
  event, or a lease breach. Liveness probe: tailnet peer present +
  SSH banner from the workspace container.
- **Concurrent SSH.** SSH terminates in the workspace container's
  OpenSSH sshd, which admits concurrent connections (measured:
  4 parallel connections with 5 s sleeps finished in 12 s wall,
  all exit 0) — the one-connection-at-a-time property belongs to
  Colab runtimes and their bridge channel, not to this venue.
  Each connection pays roughly 1–2 s of CONNECT setup through the
  proxy. `bin/venue-run` still launches jobs detached (nohup +
  exit file) and polls their records: drop-safety by dispatcher
  design, so a lost client connection never kills a job — never
  a channel constraint.
- Registration is a test of the venue layer's genericity: it should
  register through configuration and records, with no massive code
  change. Any surface that cannot name `local` beside `colab` is
  the gap list, priced per file.

## Standing maintenance rule

This template is a living source of record, not a one-time setup.

- A job on this venue that hits a missing dependency, a wrong flag, or
  a stale instruction is fixed in the template and in this doc in the
  same change — the `Dockerfile`, the compose file, or the step that
  was wrong. Installing a package or patching a config inside the
  running container only is a defect: the fix dies on recreate and
  the next setup re-hits it.
- A container-local hotfix may unblock a running job, but it is not
  done until the template carries it and the image rebuilds clean
  from the template (`docker compose build --no-cache ubuntu` for a
  dependency change).
- Same rule for the overlay network: an auth, approval, DNS, or
  ACL step that had to be discovered live is written into the
  overlay network section below in the same change, in the place
  the next setup will look.

## Overlay network setup, in full

The tailnet side is configured once in the admin console
(https://login.tailscale.com/admin), by the operator — the agent VM
is a client-only member and cannot administer, approve, or accept
invites for the tailnet.

1. **OAuth trust credential** — Settings > OAuth clients >
   create a client for this venue: devices and auth-keys
   write scopes, associated with the venue's tag. The tag
   must stand in the tailnet policy's `tagOwners` first
   (naming the operator), or keys minted with it are
   refused. Plant the client id and secret through setup
   into the instance `.env`; never share the secret: not
   in chat, not in a commit, not in a log. A secret that
   has appeared anywhere is revoked here and replaced.
   The sidecar's bootstrap exchanges this pair for a
   one-off preauthorized join key on any start that needs
   one — there is no reusable auth key, and nothing
   rotates on a 90-day clock.
2. **MagicDNS** — DNS page: enable MagicDNS so the node is reachable
   by its node name, not only by its `100.x` address. Either form
   works; the agent side must keep using one form consistently,
   because its tunnel approval is per exact address.
3. **Device approval** — not an act in this form: the
   bootstrap's minted keys are preauthorized, so a node
   joins approved, and a device-approval setting does not
   gate it. A node that built and started but never
   appears in the connecting peer's `tailscale status` is
   a bootstrap failure — read its journal in
   `docker logs agent-tailscale` before debugging Docker.
4. **Key expiry for the node** — a tagged node's key does
   not expire, so no console act stands here. A node that
   reads logged-out server-side anyway is the bootstrap's
   dead-state case: its next start deletes the stale
   record and re-joins under the same name.
5. **Hostname** — the node's name is chosen at setup (`--name`,
   e.g. the machine's branding) and carried in the instance `.env`
   as `TS_HOSTNAME`, which the compose reads. Name every machine:
   an unnamed install takes the template default `agent-ubuntu`,
   and the tailnet counter-suffixes a duplicate (`agent-ubuntu-1`)
   instead of refusing it. A rename in the console (Machines > ...
   > Edit machine name) changes the MagicDNS name and must be
   mirrored in `.env` (then `docker compose up -d tailscale`), or
   the two drift.
6. **What is not used** — no exit node, no subnet routes, no
   Tailscale SSH (see Architecture), no funnel/serve. The
   venue's tag is not optional in this form: every join key
   the bootstrap mints carries it and the joined node is
   owned by it, so the tag stands in the policy's
   `tagOwners` from the credential's creation (item 1).
7. **Invite links** — an `/admin/invite/...` link shares a device or
   invites a user, and is accepted in a browser by a tailnet admin.
   It is not an auth key, does not join the container, and cannot be
   consumed by the agent VM or by `docker compose`.
8. **Sidecar mechanics** — `TS_USERSPACE=false` + `/dev/net/tun` +
   `net_admin` is kernel-mode networking, which the shared-network
   workspace container requires. If the sidecar log shows a TUN
   failure, the host is missing `/dev/net/tun` in WSL (Docker Desktop
   provides it; a bare docker-ce install in WSL may need the host
   rebooted after a WSL update) — userspace mode is not a fallback
   here, because the workspace service would lose inbound SSH.

## One-command setup (the normal path)

Clone the repo, run one command, answer two prompts. No file is
edited by hand and no heredoc is pasted — the script does every
step in the manual list below, in order:

```bash
git clone <this repo> && cd <this repo>
pipeline/venue/adapters/local/setup.sh
```

Plan of what the script does:

1. Prompts (or takes flags / env) for the venue's OAuth client
   pair and tag and the connecting agent's SSH public key;
   limits are flags with defaults: `--cpus`, `--mem`,
   `--workspace-gb`, `--total-gb`, `--target` (default
   `$HOME/venue-host`), `--name` (the tailnet node name;
   default `agent-ubuntu` — name each machine), `--tag`
   (default `tag:venue-<name>`). Fully non-interactive form,
   with example values: `setup.sh --oauth-client-id ...
   --oauth-client-secret ... --tag tag:venue-host-a
   --authorized-key '...' --name host-a --cpus 4 --mem 8g
   --workspace-gb 96 --total-gb 128 --yes`. The OAuth client
   is the venue's trust credential, created once per venue in
   the console (Settings > OAuth clients; devices and
   auth-keys write, associated with the venue's tag, whose
   `tagOwners` entry names the operator). No reusable auth
   key is planted: the sidecar's bootstrap mints a one-off
   preauthorized join key from this pair on any start whose
   state volume is absent or dead.
2. Copies `template/` into the target and writes the instance
   `.env` (OAuth pair + tag + limits + derived guard
   thresholds) at mode 600 and `authorized_keys`. A re-run
   preserves an existing `.env` OAuth pair — rotation is
   explicit flags, never a side effect.
   The GitHub clone key rides the same way: `--github-key-file`
   copies it into the instance as `id_venue` (mode 600, preserved
   on re-runs), the template carries the pinned `known_hosts_venue`,
   and the entrypoint plants both into the agent's `.ssh` and git
   config on every container start.
3. Creates the workspace image at the requested size, mounts it,
   and adds the `/etc/fstab` remount line if absent.
4. Installs the disk-guard cron idempotently.
5. `docker compose up -d --build`, then prints the tailnet peer
   list and the toolchain/caps smoke. A peer list that shows only
   the node itself means the credential came from the wrong tailnet (see
   Overlay network setup) — the script surfaces it, the operator fixes
   the credential and re-runs.

The generate half is testable without Docker: `--skip-docker
--skip-mount` writes every file and stops. Verified that way
against the tracked template (files complete, `.env` 600, compose
parses).

## Operate — start, stop, status

Every command runs on the host, in WSL, from the instance folder
(the `--target` chosen at setup; default `$HOME/venue-host`):

```bash
cd "$HOME/venue-host"
docker compose up -d            # start both services
docker compose up -d --build    # start, rebuilding after a template change
docker compose ps               # status: both containers
docker exec agent-tailscale tailscale status   # tailnet status: own 100.x, peers
docker compose restart          # restart both services in place
docker compose stop             # stop both (state kept; the node goes offline)
docker compose down             # stop and remove the containers and network
```

- `down` keeps the `tailscale-state` volume and `./workspace`, so
  the next `up -d` rejoins with the same node identity and name.
- Stop only the tailnet side with `docker compose stop tailscale`:
  the node leaves the tailnet while the workspace container keeps
  running (unreachable, but its state is untouched).
- Reset all scratch: `docker compose down && docker compose up -d`
  (what survives is listed under Containment).

### Rebuilds — what is restored, what is lost

A rebuild (setup re-run, image rebuild, container recreate) is
invisible to jobs by construction:

- **Restored by provisioning:** the toolchain — node among
  it — and the Chromium OS libraries (the image), the SSH
  authorized keys and the GitHub clone
  plant — key, pinned host keys, git config (the entrypoint,
  from the instance folder, on every start), the SSH host keys
  (their volume), the tailnet identity (the tailscale-state
  volume — and a wiped volume is a bootstrap case, not a
  re-plant case: the sidecar deletes any stale record under
  its name and re-registers under the same name from the
  planted OAuth pair, with no console act), and the
  workspace (its disk image).
- **App tooling is not template:** the template carries no
  single-workload tooling. A workload-specific CLI and its
  login (the standing case was a stateful vendor CLI and its
  deploy login, removed from the template on that basis) belong to
  the workload's own seat and are provisioned outside the
  venue machinery; no instance carries them by virtue of
  the template, and a rebuild neither restores nor loses
  them on the venue side.
- **Lost, by accepted disposition:** the rest of the container
  filesystem — including the agent home's `runs` directory with
  any run outputs not yet collected, and anything installed by
  hand inside the container.
  Host-side run records survive a rebuild; work whose outputs
  were not collected is re-fired by its owning lane from those
  records. Run outputs are regenerable, so they are not carried
  across rebuilds — a job that must survive a rebuild writes to
  `/workspace`.

## Setup (host, in WSL) — manual fallback, what the script does

1. Create the venue's OAuth trust credential: Tailscale
   admin > Settings > OAuth clients — devices and auth-keys
   write, associated with the venue's tag (the tag's
   `tagOwners` entry names the operator). Revoke any
   credential whose secret has appeared in chat, logs, or
   a commit, and issue a fresh one the same way.
2. `cp .env.example .env`, put the OAuth client id and
   secret and the venue tag in `.env`, `chmod 600 .env`.
   `.env` is gitignored; never paste the secret anywhere.
3. `cp authorized_keys.example authorized_keys`, add the connecting
   agent's SSH public key (one `ssh-ed25519 ...` line).
4. `mkdir -p workspace` — this folder, and only this folder, is mounted
   at `/workspace` in the container.
5. `docker compose up -d --build`
6. Verify from the host:
   `docker logs agent-tailscale` (look for a successful login),
   `docker exec agent-tailscale tailscale status` (own `100.x` address),
   `docker logs venue-host` (sshd listening).
   If the node does not appear in the tailnet, read the
   bootstrap journal in the same log: the `venue-bootstrap`
   lines name the act that failed. Joins are preauthorized
   by the minted key — there is no device-approval step.
7. Verify from the agent side: SSH through the proxy to
   `agent@<node tailnet IP>` and read back
   `hostname && df -h /tmp /workspace && nproc && free -h`.
8. Smoke the toolchain in the container — every line must print a
   version, and a miss here is a template defect under the standing
   maintenance rule, fixed in the `Dockerfile`, not in the container:
   `docker exec venue-host bash -lc 'python3 --version; node --version; uv --version; git --version; rg --version | head -1; fd --version; sqlite3 --version; sshd -h 2>&1 | head -1 || true'`

## Containment — disk budget (per-instance total)

Each instance gets a total disk budget, set at setup
(`--total-gb`, carried in the instance `.env`): a workspace hard
cap plus a guarded Docker share adding up to that total. An
uncapped bind mount and overlay are the creep path — without the
image below, the workspace presents the WSL distro's full disk
and the container overlay the host's.

- **Workspace: hard cap.** `workspace/` is a fixed-size ext4 disk
  image (`workspace.img`, sparse `truncate -s <size>G` +
  `mkfs.ext4`, loop-mounted at `workspace/`; an `/etc/fstab` line
  remounts it on WSL start), sized by `--workspace-gb`. The
  container's bind mount then presents exactly that size; writes
  fail `ENOSPC` inside the venue, never on the host. Convert while
  the workspace is empty — conversion replaces the directory's
  contents.
- **Docker storage: the remaining share, guarded — no hard cap
  exists on Windows.** Images, container writable layers, and
  named volumes live in Docker Desktop's WSL disk image
  (`%UserProfile%\AppData\Local\Docker\wsl`). On the WSL 2 backend
  there is no disk-image size setting (that slider is macOS-only);
  resource limits on Windows are managed by Windows itself, via
  `%UserProfile%\.wslconfig` (`[wsl2] memory= / processors= / swap=`),
  which caps the whole WSL 2 VM — every distro and Docker together —
  so it is a coarser lever than the per-container cgroup caps.
  Docker storage is therefore held to its share (total minus
  workspace) by the guard below plus prune discipline
  (`docker system df` / `docker system prune`), not by a hard cap.
- **Guard:** `disk-guard.sh` in the template, on a 15-minute WSL
  cron — it sums the instance's whole footprint against the
  assigned cap: warns at total−8 GB, stops the workspace container
  at the total (thresholds read from the instance `.env`). The
  footprint is the instance folder plus the container backend's
  data file where the backend keeps one outside the folder: on
  the WSL / Docker Desktop backend the containers' writable
  layers live in `docker_data.vhdx`, whose physical size
  `docker system df` under-reports by orders of magnitude (it
  accounts live objects, not the file — a measured specimen:
  system df 1.768 GB against a 701.9 GB file while a folder-only guard
  watched the folder cross its cap and the host drive filled
  past the allowance). setup.sh writes the data file's path
  into the instance `.env` (`DISK_GUARD_VHDX`) when it finds
  one; with none configured, the measure is the folder alone.
- **Trim:** one script, one loop — `host-trim.sh` at
  `adapters/local/`, a Git Bash script run on the Windows
  side, outside WSL, so it survives a Docker/WSL death
  (the in-WSL template form is retired; setup.sh installs
  no trim cron, and strips a legacy one). The guard only
  ever stops; the trim is what shrinks. A vhdx never
  shrinks when the guest frees blocks, so a guard-only
  estate crosses its cap once and stops forever (the
  standing specimen: a 172G file against the 128G cap, the container
  stopped every quarter while the guest stood nearly empty).
  The trim measures both data files (docker_data.vhdx and
  the distro's ext4.vhdx) and decides on a guest-side
  reclaim, never on size alone: prune plus the configured
  discard pass first, a compact only when the reclaim
  clears the floor, no-progress counting to an escalation
  bound where the loop reclaims actively under
  clean-session disposability (as configured by
  `host-trim.conf`'s reclaim set) before any state is
  reported upward. Three standing guards bind every
  pass: a threshold act never restart-decides a stack
  carrying live runs (the pass reads the runs' exit and
  root-pid faces inside the container and defers,
  unlatched, while any run stands live or the read
  fails); the effective trigger is the larger of
  TRIGGER_GB and the venue's JOB_ENVELOPE_GB, so an
  admitted job's own envelope cannot trip the trimmer;
  and the decision lines carry the container's overlay
  usage and the run trees' mass, so the escalation can
  name the mass it faces. The loop's lifecycle is
  machinery end-to-end: an exhausted or no-win pass
  parks it (CHECK-only at PARK_INTERVAL_MINUTES) until
  the measured state changes; each cycle fast-forwards
  its own clone and re-execs on a landed cure; setup
  arms it at formation and a WSL-side keeper
  (host-trim-keeper.sh, planted in the instance and
  cronned in the distro) re-arms it when its state
  face goes stale — no owner act starts, stops,
  restarts, or updates it. When the set names purge, the
  escalation's last tier deletes docker_data.vhdx
  itself with the estate stopped and lets Docker
  Desktop recreate it clean (the CLI form of
  Troubleshoot -> Clean / Purge data), then rebuilds
  the instance stack from its own compose — the
  instance dir and the distro's own disk survive, the
  images, containers, and named volumes do not. The
  purge recovery is offline: setup saves the stack's
  images as archives in the instance's `cache/` on
  every run that builds (the reset kit carries
  copies), and the recovery loads them after Desktop
  restarts and before the compose up, so the path
  pulls nothing and builds nothing; an instance with
  no archives standing falls back to the network
  build, logged as LOAD-ABSENT. The plant is kept,
  not just formed: the instance's cache-guard (same
  cron family as the disk guard) re-saves any archive
  missing or stale against the standing images on
  its cadence, so a formation that predates the plant
  — or an image rebuilt after it — heals within a
  cadence instead of at the next rebuild. The form is proven by
  a drill before it is trusted live: on a sacrificial
  estate (or, for the recovery half alone, by removing
  the stack's containers and images on a live one),
  run the purge path and read the log for the LOAD
  line and a compose up with no pull and no build.
  The script's standing acceptance test is the
  owner's toy-scale rig form, which convicted three
  defects in one morning: a copy of the script at a
  toy trigger against a named volume filled with
  random data (zero fills are elided by the vhdx
  layer and prove nothing), the rig's state reset
  between runs, and no manual removal afterward, so
  the pass is read against the standing estate. A
  change to this script survives that rig — the
  gate, the escalation's faces, the discard, and the
  compact each read in its lines — or it does not
  land on the rig's evidence. A compact stops Docker Desktop, shuts
  WSL down to release the file, compacts from Windows
  (Optimize-VHD, diskpart fallback), restarts the engine
  and the stack, and logs the file's size before and
  after, every line timestamped. The guard's stop remains
  the backstop. Inside the container, `runs-guard.sh`
  carries the settle half: a run dir archives on its
  terminal face past a 30-minute grace
  (the collector's pull window), the archive prunes at 2
  hours, quiet staging roots drop outright, and the sweep
  issues fstrim so freed blocks are released to the file
  for the next compact. host-trim is self-contained on
  the Windows side: `host-trim-reclaim.sh` beside it (the
  sourced act half — the pair is the plant; a plant
  without it refuses by name) and `host-trim.conf` beside
  it (shape: `host-trim.conf.example`) carries the interval, trigger,
  extra data files, the other consumers it measures and
  prunes, the log location, and the restart targets, and
  `host-trim.state` carries the last run's epoch, action,
  and sizes — an invocation inside the configured interval
  is a logged SKIP, so the cadence is the config's under
  either driver and nothing is read from WSL-side config.
  Its lifecycle is docker's form: `--detach` starts the
  loop in the background and returns at once (the pid
  stands in host-trim.pid beside the state), `--stop`
  stops it by that pid, `--status` reports running or not
  with the last state face, `--logs` tails the log, and
  `--loop` remains the foreground form.
  On Windows this is the primary enforcement for the Docker
  share, not a backstop. Docker Desktop's Resource Saver
  (Settings > Resources) additionally idles Docker's own
  CPU/RAM when no container is running; it does not bound disk.
- `/tmp` in the workspace container is a 2G tmpfs (inside the Docker
  cap): temp files cannot fill the host disk and vanish on removal.
- `/dev/shm` is 2G (`shm_size` in compose), not the 64M Docker
  default: native writers that mmap shared segments under parallel
  load (the columnar engine's COPY under parallel test workers is
  the measured case) bus-error at the default ceiling.
- Container logs capped (10m x 3, both services).
- CPU/memory/pids are capped via `deploy.resources.limits` in
  compose (`COMPUTE_MEM` / `COMPUTE_CPUS` / `COMPUTE_PIDS` in `.env`). A specific
  host's allocation is instance state, recorded in the untracked
  `adapters/local/instance/` folder — the tracked template carries
  example values only. The legacy `mem_limit`/`cpus` keys are ignored by Compose
  v2 — verified live, an uncapped container saw all host CPUs and RAM.
- Reset all scratch: `docker compose down && docker compose up -d`.
  Host state that survives is only `./workspace` (the image) and the
  `tailscale-state` volume.

## Troubleshooting

- Node absent from `tailscale status` on the agent VM: a revoked
  OAuth credential, a bootstrap act that failed (its journal in
  `docker logs agent-tailscale` names it), or the sidecar
  failing on `/dev/net/tun` — read the log first.
- Windows host SSH answering on the host's own tailnet IP (port 22) is
  the Windows OpenSSH server, not the container. It proves the host is
  on the tailnet; it does not prove the container is reachable.
- A shared-device invite link is accepted in the admin console by the
  tailnet owner; an agent cannot accept it from its client-only VM.
- New connections through a forwarder failing while established work
  runs on: read the forwarder's state file, `<pin>.state.json` beside
  the target's pin file (the pin path is the target's `fwd_pin` in the
  lease config). It records, per credential source (`last_good`,
  `launch`, `pin_file`) and overall, the last CONNECT outcome
  (`established` / `proxy-407` / `connect-error`), attempt and failure
  counts, the open failure streak (`consecutive_failures`,
  `failing_since`), and — when the instance restarted — a
  `previous_instance` summary of its predecessor. Source names and
  outcomes only; no credential material is ever in it. Two shapes:
  every source failing under one `started_at` is a credential
  rotation window (the liveness checker reports it as
  `forwarder-credential-exhaustion` once the streak outlasts a beacon
  cadence); a `started_at` reset whose `previous_instance` left clean
  outcomes is an instance death, not exhaustion. The remedy for
  exhaustion is the recorded one: refresh the pin from a live agent
  shell (the beacon restocks only under the stocking rule — a 407 is
  never stocked) and let `ensure_transport` revive the forwarder on
  the refreshed pin; no hand-editing of the state file — it is the
  forwarder's own record, rewritten on its next outcome.

## Status

The proving path is complete: a host set up by the one-command
setup is reachable by SSH from the agent side, with workspace
write, the full toolchain, and its caps verified from inside the
container. A specific host's live status and allocation are
instance state, in the untracked `adapters/local/instance/`
folder.

As a session, a local venue's character is the inverse of a
Colab session:

- **Lifetime: near-unlimited.** No lease, no deadline, no reap. It
  is up whenever the host computer is on, and down when it is shut
  down — availability is the power state, nothing else.
- **Storage: static.** The workspace is a persistent disk image
  on the host, sized at setup, not session scratch: files survive
  container recreates, reboots, and any future adapter's sessions.
- **Budget: none.** Unmetered, zero-priced (see Venue character).

Runner registration is the Tier 1 small change priced in the
audit record; running jobs through the runner (Tier 2, an SSH
adapter) is a separate commission, not part of this proving path.
