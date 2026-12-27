#!/usr/bin/env python3
"""The launch path's front end: verified pre-launch uploads,
and the orphan notes an acquire refusal prints (E1, runner
half) so a refusal names the state that may have caused it.
"""

import hashlib
import sys
import json
import os
import re
import subprocess
import time
from pathlib import Path

from .foundation import (
    PLATFORM_ARGV,
    REPO,
    colab,
    json_object_from_output,
    lease,
    transfer,
)
from .manifest_shape import parse_transport, transport_error
from .reap import REAP_SELECT_SOURCE, build_launch_stamp
# The run-dir leg (run_upload_dir, ensure_run_dir,
# ensure_run_subdirs) lives in run_dir.py — decomposed
# along its seam when its cure outgrew this file's band;
# the names re-export so standing consumers (execute,
# payload_clone, the suites) resolve them as before.
from .run_dir import ensure_run_dir, ensure_run_subdirs, run_upload_dir
from .upload_plain import probe_slot, upload_with_retries
from .upload_window import (
    channel_stall_error,
    degraded_gate,
    upload_budget_s,
)
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
# Pre-launch uploads above this size move through the chunked
# transfer (which verifies the whole-file hash) instead of the
# plain upload: the single-file ceiling the fs tools enforce.
UPLOAD_CHUNK_THRESHOLD_BYTES = 50 * 1024 * 1024

# The plain upload's size-scaled timeout and the plain
# path's two legs (the verify-probe phase, the byte
# upload) live in upload_plain.py — decomposed along
# the upload_one seam on the run_dir.py precedent when
# the stall packet's item-2 disciplines landed here.


def rewrite_upload_args(args, upload_names, run_id) -> list:
    """Point manifest args that name an upload at the run's
    own copy (Step 5): an arg that is exactly
    /content/<name>, or a path under it, for a name among
    upload_names (the manifest's upload basenames) becomes
    /content/runs/<run_id>/<name>... Args naming anything
    else — files other channels place, the job's own argv —
    pass verbatim: only the runner's own uploads moved. The
    extra args after -- are the operator's own argv and are
    never rewritten (the caller passes only the manifest's
    args here)."""
    if not upload_names:
        return list(args)
    base = f"/content/{run_upload_dir(run_id)}"
    out = []
    for a in args:
        rewritten = a
        if isinstance(a, str):
            for name in upload_names:
                if a == f"/content/{name}":
                    rewritten = f"{base}/{name}"
                    break
                if a.startswith(f"/content/{name}/"):
                    rewritten = f"{base}/{name}" + a[len("/content/" + name):]
                    break
        out.append(rewritten)
    return out


def _chunk_progress(heartbeat):
    """The chunked transfer's per-part progress callback
    (transfer.chunked_upload's progress surface): each
    emission — once the part count is known, then after
    every part lands or is skipped — restamps the launch
    window through the heartbeat the window threads in,
    so a long chunked upload's record ages from its last
    part rather than its first call (inside one transfer
    the window otherwise stamps nothing: a live driver
    mid-transfer and a dead one read identically on the
    record face for the transfer's whole budget). No
    heartbeat, no callback: the transfer runs exactly
    as before."""
    if heartbeat is None:
        return None

    def _progress(_info):
        heartbeat()

    return _progress


def upload_one(session: str, src: Path, dest_name: str, tag: str, remote_dir: str | None = None, heartbeat=None, batch=None) -> str | None:
    """One pre-launch upload, verified before the job starts.
    A failed or short transfer is an error HERE — never a
    missing file discovered inside the job later (a
    ~100 MB snapshot bundle's plain upload failed with its
    return code unchecked and the run proceeded without it).
    Large files move chunked (hash-verified by the transfer);
    smaller files move plain and are verified by remote size
    AND SHA-256 through a probe exec in the session's working
    directory, the reader's own model. With remote_dir (the
    run's upload directory, run_upload_dir) the file lands at
    <remote_dir>/<dest_name> instead of the bare session-root
    slot; the verify is identical, and errors and the launch
    journal keep naming dest_name. Returns an error string,
    or None on a verified landing.

    heartbeat, when the window passes one (execute's
    launch-window stamp), is invoked before every funnel
    call this upload makes — the transfer, the plain
    upload, each verify-probe attempt — so the record's
    launch_window_at prices the window's last call, not
    its birth: the stale-starting clock
    (starting_settle._freshest_launcher_stamp) reads the
    stamp as launcher evidence, and a live-but-slow window
    refreshes it per call while a dead one ages from its
    last call. The kill specimen landed
    inside this function's verify-probe exec, ~45 s after
    the record's birth, with no stamp between birth and
    the probe to say the window had ever moved.

    The plain path rides the transfer's disciplines
    (stall packet item 2): the probe reads the slot
    before the byte upload, and a slot already holding
    the verified bytes skips the upload entirely; the
    byte upload itself retries inside the file's wall
    budget under the transfer's attempt form. The
    chunked path above already carries both disciplines
    in its own form (per-part attempts, per-part SHA
    resume) and is untouched.

    batch, when execute threads a fresh window's
    batched-verify face in (upload_batch, stall packet
    item 3), replaces this leg's two probe phases with
    the face's window-wide reads: the batched pre read
    decides the leg (a verified slot takes the skip, a
    differing slot uploads under the retry discipline
    with its verify deferred to the face's batched post
    read at finish), and an abstention — the leg
    unpriced, or the batched read unanswered — falls
    through to the per-leg form entire. The chunked
    path never consults the face: a leg over the
    threshold rides the transfer unconsulted, priced
    or not."""
    slot = f"{remote_dir}/{dest_name}" if remote_dir else dest_name
    # The window's stall policy (upload_window): one wall
    # budget for this file's whole discipline, consulted
    # between attempts, and the session gate, consulted
    # before any retry stacks against a degraded session.
    window_started = time.monotonic()
    budget_s = upload_budget_s()
    gate_error = degraded_gate(session, dest_name)
    if gate_error is not None:
        return gate_error
    # Every outcome is journaled as launch-channel health
    # (sync/lease/sessions/health.py): adoption ranks sessions by it.
    # Every call is timeout-guarded: colab() re-raises
    # TimeoutExpired by design, and an unguarded timeout here
    # killed the launcher by exception and stranded the run's
    # record (five consecutive consol launches died
    # at this probe) — a timeout is an upload failure with an
    # error string, never a dead launcher.
    if src.stat().st_size > UPLOAD_CHUNK_THRESHOLD_BYTES:
        # The chunked transfer enforces its own wall budget
        # (transfer.UPLOAD_BUDGET_S); its stall verdict maps
        # to the window's named error below.
        if heartbeat is not None:
            heartbeat()
        up = transfer.chunked_upload(session, src, slot, staging_token=tag, progress=_chunk_progress(heartbeat))
        lease.append_launch_outcome(REPO, session, "upload", bool(up["ok"]), dest_name)
        if not up["ok"]:
            if up.get("channel_stall"):
                return channel_stall_error(dest_name, "chunked upload", time.monotonic() - window_started, budget_s)
            return f"chunked upload failed: {json.dumps(up)[:300]}"
        return None
    size_bytes = src.stat().st_size
    # The probe file is named per slot, not per run alone:
    # a run uploads several files under one tag, and an exec
    # channel that stages a file by name and keeps the first
    # copy it saw (the fake CLI's staging) would run the
    # FIRST upload's probe for every later one — verifying
    # the wrong file and failing the launch on a foreign
    # size. One name per slot makes each probe's staged copy
    # its own on any channel.
    probe = REPO / "var" / f"upload-probe-{tag}-{slot.replace('/', '_')}.py"
    probe.parent.mkdir(parents=True, exist_ok=True)
    # The probe reports size and SHA-256. Size alone was once the
    # verify: a foreign file of the same size
    # in the shared /content/<basename> slot passed it, and an
    # overwrite landing between probe and launch was invisible
    # either way — the B3-S3b mislandings (a wrap copy carrying
    # another lane's bytes, a runner-script copy likewise).
    # The hash makes a wrong-bytes landing a launch failure
    # here; the per-run upload directory (Step 5) closes the
    # overwrite window itself — no other launch writes here.
    expected_sha = hashlib.sha256(src.read_bytes()).hexdigest()
    probe.write_text(
        "import hashlib, json, os\n"
        f"p = {slot!r}\n"
        "if os.path.exists(p):\n"
        "    h = hashlib.sha256()\n"
        "    with open(p, 'rb') as fh:\n"
        "        while c := fh.read(1024 * 1024):\n"
        "            h.update(c)\n"
        "    print(json.dumps({'size': os.path.getsize(p), 'sha256': h.hexdigest()}))\n"
        "else:\n"
        "    print(json.dumps({'size': None, 'sha256': None}))\n"
    )
    # The batched consult (item 3): the face's pre read
    # has priced this slot against the window's whole
    # leg list in one exec. A verified slot takes the
    # skip on that reading, journaled exactly as the
    # per-leg skip below; a differing slot uploads under
    # the retry discipline and defers its verify to the
    # face's batched post read (the defer carries this
    # leg's own probe file and window clocks, so the
    # face's fallback on an unanswered post read is the
    # per-leg verify entire). An abstention falls
    # through to the per-leg form below.
    if batch is not None:
        verdict = batch.pre_verdict(slot, size_bytes, expected_sha)
        if verdict == "skip":
            lease.append_launch_outcome(REPO, session, "probe", True, f"{dest_name}: upload skipped — the slot already holds the verified bytes")
            return None
        if verdict == "upload":
            error, detail = upload_with_retries(session, src, slot, dest_name, size_bytes, window_started, budget_s, heartbeat)
            if error is not None:
                lease.append_launch_outcome(REPO, session, "upload", False, detail)
                return error
            batch.defer(slot, probe, dest_name, size_bytes, expected_sha, window_started, budget_s)
            return None
    # The probe-before-upload skip: the probe reads the
    # slot before any byte moves. A slot already holding
    # the expected size and hash — a re-entered window's
    # verified leg, the re-fire case — skips the byte
    # upload entirely and proceeds on the probe's verdict,
    # and the skip is journaled as this leg's outcome on
    # the launch-health journal, naming the skip. A stall
    # reading fails the file on the probe's own stall
    # faces: the channel just proved stalling across the
    # probe's full discipline, and the window does not
    # stack an upload on it. A mismatch is information
    # about the slot's current bytes (other bytes, or
    # none — the fresh slot): the upload proceeds, and
    # the post-upload probe gates as it always has.
    outcome, error, detail = probe_slot(session, probe, dest_name, size_bytes, expected_sha, window_started, budget_s, heartbeat)
    if outcome == "match":
        lease.append_launch_outcome(REPO, session, "probe", True, f"{dest_name}: upload skipped — the slot already holds the verified bytes")
        return None
    if outcome == "stall":
        lease.append_launch_outcome(REPO, session, "probe", False, detail)
        return error
    error, detail = upload_with_retries(session, src, slot, dest_name, size_bytes, window_started, budget_s, heartbeat)
    if error is not None:
        lease.append_launch_outcome(REPO, session, "upload", False, detail)
        return error
    outcome, error, detail = probe_slot(session, probe, dest_name, size_bytes, expected_sha, window_started, budget_s, heartbeat)
    if outcome == "match":
        lease.append_launch_outcome(REPO, session, "probe", True, dest_name)
        return None
    lease.append_launch_outcome(REPO, session, "probe", False, detail)
    return error


# The plant probe's budget: one bounded ssh greeting plus
# local file/config reads — a pre-clone gate, never a second
# launch, so its confession stays at seconds scale.
PLANT_PROBE_TIMEOUT_S = 120


def verify_git_plant(session: str, run_id: str, heartbeat=None) -> str | None:
    """Verify the session's GitHub git plant before a branch
    clone trusts it (plant cure). The plant —
    the account key and the pinned known-hosts in the
    session's ssh directory, plus the global git config that rewrites
    github.com HTTPS clone URLs to SSH through them — is a
    standing precondition planted by the plant-github-key
    job, and nothing in the rotation path re-fires that job:
    a generation that never received the plant, or received
    a split one (config and key present, the known-hosts
    half absent), otherwise surfaces only inside the clone
    as a bare "Host key verification failed" that names
    neither the plant nor its cure. The probe checks the
    plant on its own terms: both halves on disk, the global
    config the clone actually reads (the insteadOf rewrite —
    the entry keyed by the SSH base, holding the HTTPS base
    as its value, exactly as the plant writes it — and a
    core.sshCommand naming the planted known-hosts file
    with StrictHostKeyChecking held at yes), and the
    plant script's own functional proof, the ssh greeting
    to github.com over the planted key and hosts. Returns
    None when the plant is healthy; else an error naming
    the plant and the checks it failed."""
    driver = REPO / "var" / f"plant-probe-{run_id}.py"
    driver.parent.mkdir(parents=True, exist_ok=True)
    driver.write_text(
        "import json, os, subprocess\n"
        "home = os.path.expanduser('~')\n"
        "key = os.path.join(home, '.ssh', 'id_venue')\n"
        "hosts = os.path.join(home, '.ssh', 'known_hosts_venue')\n"
        "checks = {}\n"
        "checks['key'] = os.path.isfile(key)\n"
        "checks['hosts'] = os.path.isfile(hosts) and os.path.getsize(hosts) > 0\n"
        "def cfg(name):\n"
        "    r = subprocess.run(['git', 'config', '--global', '--get', name], capture_output=True, text=True)\n"
        "    return r.stdout.strip()\n"
        "checks['rewrite'] = cfg('url.git@github.com:.insteadOf') == 'https://github.com/'\n"
        "ssh_cmd = cfg('core.sshCommand')\n"
        "checks['ssh_command'] = 'known_hosts_venue' in ssh_cmd and 'StrictHostKeyChecking=yes' in ssh_cmd\n"
        "greeting = ''\n"
        "if checks['key'] and checks['hosts']:\n"
        "    try:\n"
        "        r = subprocess.run(['ssh', '-i', key, '-o', 'UserKnownHostsFile=' + hosts, '-o', 'StrictHostKeyChecking=yes', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=20', '-T', 'git@github.com'], capture_output=True, text=True, timeout=60)\n"
        "        greeting = (r.stdout + r.stderr).strip()\n"
        "    except Exception as exc:\n"
        "        greeting = f'probe error: {exc}'\n"
        "checks['greeting'] = 'successfully authenticated' in greeting\n"
        "failed = [name for name, ok in checks.items() if not ok]\n"
        "print(json.dumps({'failed': failed, 'greeting': greeting[-200:]}))\n"
    )
    if heartbeat is not None:
        heartbeat()
    try:
        r = colab("exec", "-s", session, "--timeout", str(PLANT_PROBE_TIMEOUT_S), "-f", str(driver), timeout=PLANT_PROBE_TIMEOUT_S + 60)
        out = r.stdout or ""
    except subprocess.TimeoutExpired:
        return f"git plant probe on session {session} timed out"
    try:
        verdict = json_object_from_output(out)
    except ValueError:
        return f"git plant probe on session {session} returned no verdict: {out.strip()[-200:]}"
    if not isinstance(verdict, dict) or not isinstance(verdict.get("failed"), list):
        return f"git plant probe on session {session} returned a malformed verdict: {out.strip()[-200:]}"
    if verdict["failed"]:
        return (
            f"git plant on session {session} failed its {', '.join(verdict['failed'])} check(s) — "
            "the session carries no healthy GitHub plant (plant it with the plant-github-key job); "
            f"greeting: {verdict.get('greeting') or 'not attempted'}"
        )
    return None


def prepare_branch(session: str, transport: dict, clone_url: str, dest: str, run_id: str, heartbeat=None) -> "tuple[str | None, dict]":
    """Drive the run's own base clone to the declared branch
    tip before launch (branch transport plan, Step 2): the
    snapshot build and the code-payload upload are skipped —
    the session fetches the branch from origin through the
    base-clone substrate (sync/base_clone.sh, extended to the
    named branch), which refuses a fetched tip that differs
    from the announced SHA; the echoed HEAD is asserted
    against the announcement here as well. A mismatch or an
    unreachable origin is an error HERE — the branch path
    never substitutes the bundle mid-launch; the fallback is
    the manifest's declaration (no transport named), made
    before the fire. Returns (error, info): on success error
    is None and info carries the dest and the asserted head.
    The fetch moves on the session's own channel, which
    reports no byte count, so no fetch size is claimed.

    The clone lands in the run's own dest —
    /content/runs/<run_id>/<dest> — never the shared
    per-registry dest (owner ruling: no sync
    blocker on the venue job path). The base clone used to
    be one checkout per registry dest per session, and two
    launches' fetch/reset of it could not interleave; that
    shared checkout was the last state the launch lock
    serialized. A clone per run removes the state instead:
    each drive clones (or re-pins) its own copy, at the
    price of a fresh clone per run. The returned dest keeps
    naming the registry dest the clone serves — the record
    stamp's shape is unchanged; the run's copy lives under
    its upload directory, where the run's consumers resolve
    it the same way they resolve its uploads.

    Before the substrate is even uploaded, the session's
    git plant is verified (verify_git_plant): the clone
    reads the plant's config and credentials, so an
    unhealthy plant is a refusal HERE naming the plant,
    never a host-key failure buried in the clone's
    output."""
    plant_err = verify_git_plant(session, run_id, heartbeat)
    if plant_err is not None:
        lease.append_launch_outcome(REPO, session, "branch", False, "plant")
        return f"branch transport: {plant_err}", {}
    err = upload_one(session, REPO / "sync" / "base_clone.sh", "base_clone.sh", run_id, remote_dir=run_upload_dir(run_id), heartbeat=heartbeat)
    if err is not None:
        return f"branch transport: base_clone.sh upload: {err}", {}
    driver = REPO / "var" / f"branch-{run_id}.py"
    driver.parent.mkdir(parents=True, exist_ok=True)
    driver.write_text(
        "import subprocess\n"
        f"r = subprocess.run(['bash',{run_upload_dir(run_id) + '/base_clone.sh'!r},{clone_url!r},{'/content/' + run_upload_dir(run_id) + '/' + dest!r},{transport['branch']!r},{transport['sha']!r}], capture_output=True, text=True)\n"
        "print(r.stdout); print(r.stderr[-500:])\n"
    )
    if heartbeat is not None:
        heartbeat()
    try:
        r = colab("exec", "-s", session, "--timeout", "1800", "-f", str(driver), timeout=1900)
        out = r.stdout or ""
    except subprocess.TimeoutExpired:
        out = ""
    head = None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) > 3 and parts[:3] == ["base", "clone", "at"]:
            head = parts[3]
    if head is None:
        lease.append_launch_outcome(REPO, session, "branch", False, transport["branch"])
        return f"branch transport: fetch of {transport['branch']} ({transport['repo']}) did not land: {out.strip()[-300:]}", {}
    if head != transport["sha"]:
        lease.append_launch_outcome(REPO, session, "branch", False, transport["branch"])
        return f"branch transport: base clone HEAD {head} != announced sha {transport['sha']} for {transport['branch']} ({transport['repo']})", {}
    lease.append_launch_outcome(REPO, session, "branch", True, transport["branch"])
    return None, {"dest": dest, "head": head}


def stamp_transport(rec, job) -> "dict | None":
    """Stamp the record's transport at claim (branch
    transport plan): the manifest's declared
    branch form, or the bundle path a job takes by naming
    no transport, with the byte count the runner moves for
    it accumulated as the launch window advances. Returns
    the parsed branch declaration (or None) for the
    caller's own branch work. A resume re-stamps from its
    current manifest: the stamp describes this attempt's
    transport."""
    transport = parse_transport(job)
    if transport is not None:
        rec["transport"] = {**transport, "bytes_moved": 0, "fetch_bytes": None}
    else:
        rec["transport"] = {"kind": "bundle", "bytes_moved": 0}
    return transport


def resolve_branch_ctx(transport, seed_ctx) -> "tuple[str | None, dict | None]":
    """Resolve a branch declaration against the local repos
    registry before any session is held, so an unknown key
    fails the run holding nothing — the seed path's
    discipline. A run declaring both a bundle seed and
    branch transport names two transports for one tree and
    refuses here. Returns (error, ctx): ctx carries the
    registry entry's clone_url and dest for prepare_branch.
    (repo_registry is imported at call time: this module's
    load surface is the launch front end's original names,
    which the unit tests' stub foundations carry.)"""
    if transport is None:
        return None, None
    if seed_ctx is not None:
        return "branch transport: the run declares both a bundle seed (--seed) and branch transport; name one transport", None
    from .foundation import repo_registry

    try:
        registry = repo_registry.load_local_registry(REPO)
        _repo_id, entry = repo_registry.get_entry(registry, transport["repo"])
    except ValueError as exc:
        return f"branch transport: {exc}", None
    return None, {"clone_url": entry["clone_url"], "dest": entry["dest"]}


def transport_setup(rec, job, seed_ctx) -> "tuple[dict | None, str | None, dict | None]":
    """The claim-side transport sequence, in one call after
    the seed block: stamp the record's transport, fold a
    seed's bytes into the stamp, and resolve a branch
    declaration against the registry. Returns (transport,
    error, branch_ctx) — on error the caller fails the run
    with it; branch_ctx is prepare_branch's material."""
    transport = stamp_transport(rec, job)
    if seed_ctx is not None:
        rec["transport"]["bytes_moved"] = seed_ctx["manifest"]["bytes"]
    err, branch_ctx = resolve_branch_ctx(transport, seed_ctx)
    return transport, err, branch_ctx


def drive_branch_window(session, rec, transport, branch_ctx, run_id, heartbeat=None) -> "str | None":
    """The launch-window branch drive: prepare_branch, then
    stamp the asserted dest/head and the substrate upload's
    bytes on the record's transport. Returns prepare_branch's
    error, or None; the caller persists the record."""
    err, info = prepare_branch(session, transport, branch_ctx["clone_url"], branch_ctx["dest"], run_id, heartbeat)
    if err is not None:
        return err
    rec["transport"].update(dest=info["dest"], head=info["head"])
    rec["transport"]["bytes_moved"] = rec["transport"].get("bytes_moved", 0) + (REPO / "sync" / "base_clone.sh").stat().st_size
    return None


def upload_seed_files(session, seed_ctx, run_id, heartbeat=None) -> "str | None":
    """The seed's uploads: the bundle (chunked — it can
    exceed the single-file ceiling), its manifest, the
    apply script, and the argv module the apply loads land
    in the run's own directory. The apply
    (in main) writes the run's own seed dest under the same
    directory, so no seed state is shared with another run.
    Returns an error string, or None."""
    rd = run_upload_dir(run_id)
    # The seed's bundle rides the chunked transfer directly,
    # so the session gate is consulted here as upload_one
    # consults it for its own files (upload_window).
    gate_error = degraded_gate(session, seed_ctx["bundle_path"].name)
    if gate_error is not None:
        return f"bundle seed: {gate_error}"
    if heartbeat is not None:
        heartbeat()
    up = transfer.chunked_upload(session, seed_ctx["bundle_path"], f"{rd}/{seed_ctx['bundle_path'].name}", staging_token=run_id)
    if not up["ok"]:
        return f"bundle seed: chunked upload failed: {json.dumps(up)[:300]}"
    err = upload_one(session, Path(str(seed_ctx["bundle_path"]) + ".manifest.json"), seed_ctx["bundle_path"].name + ".manifest.json", run_id, remote_dir=rd, heartbeat=heartbeat)
    if err is None:
        err = upload_one(session, REPO / "sync" / "apply_bundle_remote.py", "apply_bundle_remote.py", run_id, remote_dir=rd, heartbeat=heartbeat)
    if err is None:
        # The apply payload loads the unified argv module from
        # beside itself — no venue tree exists at the payload
        # home — so the module uploads beside it under its
        # bare name.
        err = upload_one(session, PLATFORM_ARGV, "argv.py", run_id, remote_dir=rd, heartbeat=heartbeat)
    if err is not None:
        return f"bundle seed: {err}"
    return None


def build_seed_ctx(extra_args, rec) -> "tuple[str | None, dict | None]":
    """Build the bundle seed for a --seed run (the bundle
    transport's local half): resolve the named repo and
    variant against the local registry, build the snapshot
    bundle from the registry entry's local checkout (the
    same builder colab-check ships), and read the source
    repo's own git identity for the plant. Built before any
    session is held, so a local failure holds nothing.
    Returns (error, seed_ctx): seed_ctx carries the upload
    material for the launch window, and the bundle_seed
    record stamp is written to rec here.
    (repo_registry / git_identity are imported at call time,
    like resolve_branch_ctx's registry: the stub-foundation
    load surface.)"""
    from .foundation import git_identity, repo_registry

    def _extra(flag):
        return extra_args[extra_args.index(flag) + 1] if flag in extra_args and extra_args.index(flag) + 1 < len(extra_args) else None

    try:
        registry = repo_registry.load_local_registry(REPO)
        seed_repo_id, seed_entry = repo_registry.get_entry(registry, _extra("--repo"))
        seed_dest = repo_registry.variant_dest(seed_entry, _extra("--variant"))
    except ValueError as exc:
        return f"bundle seed: {exc}", None
    bundle_env = dict(env.mapping())
    bundle_env["VENUE_REPO_SRC"] = str(Path(os.path.expanduser(seed_entry["local_path"])))
    bundle = subprocess.run(["bash", str(REPO / "sync" / "make_snapshot_bundle.sh")], capture_output=True, text=True, env=bundle_env)
    if bundle.returncode != 0:
        return f"bundle seed: snapshot build failed: {bundle.stderr[-300:]}", None
    seed_manifest = json.loads(bundle.stdout)
    # The git identity plant: the seeded tree carries the
    # source repo's own configured identity (its repo-local
    # user.name/user.email), never the forming shell's
    # inheritance. No complete pair at the source → no
    # plant, and the record says so.
    seed_identity = git_identity.repo_identity(seed_entry["local_path"])
    seed_ctx = {"repo": seed_repo_id, "dest": seed_dest, "clone_url": seed_entry["clone_url"], "bundle_path": Path(seed_manifest["bundle"]), "manifest": seed_manifest, "git_identity": seed_identity}
    rec["bundle_seed"] = {"repo": seed_repo_id, "dest": seed_dest, "sha256": seed_manifest["sha256"], "bytes": seed_manifest["bytes"], "snapshot_commit": seed_manifest["snapshot_commit"], "tree": seed_manifest["tree"], "git_identity": seed_identity}
    return None, seed_ctx


def stamp_transport_span(rec) -> None:
    """Stamp the claim→launch span as the launch window
    closes (branch transport plan): the claim is the
    record's birth (started_at — a resume never re-stamps
    it, so a resumed run's span prices all its attempts),
    the launch its confirmed stamp, falling back to the
    launch exec's own stamp on the unconfirmed branches.
    (epoch is imported at call time, like resolve_branch_ctx's
    registry: the stub-foundation load surface.)"""
    from .foundation import epoch
    from .records import stamp_evidence

    claimed = epoch(rec.get("started_at"))
    launched = epoch(rec.get("launch_confirmed_at") or rec.get("launch_at"))
    if claimed is not None and launched is not None:
        rec["transport"]["claim_to_launch_s"] = round(launched - claimed, 1)
        # The window's close stamps its evidence face
        # (consolidation C1): the launch window is the
        # leg that sampled the claim-to-launch span.
        stamp_evidence(rec, "launch-window",
                       source_at=rec.get("launch_confirmed_at") or rec.get("launch_at"))




def orphan_notes(shape_id: str, shape: dict) -> list[str]:
    """E1, runner half — failure path only: after an acquire
    refusal, name any live-but-unrecorded sessions at the
    requested shape and print the verb that restores them, the
    refusal-prints-the-alternative pattern. Costs one live-list
    read, so it never runs on a hot path; never fatal — a nicety
    must not mask the refusal it annotates."""
    try:
        live = lease.live_sessions(colab, REPO)
        if not live:
            return []
        recorded = {r.get("session") for r in lease.all_records(REPO)}
        want_class = "high_ram" if (shape or {}).get("high_mem") else "standard"
        notes = []
        for entry in live:
            name = entry["session"]
            if name in recorded or entry.get("shape_class") not in (None, want_class):
                continue
            notes.append(f"venue-run: note: session {name} is live but has no lease record (orphaned) — restore it with: bin/venue-lease adopt {name}")
        return notes
    except Exception:  # noqa: BLE001
        return []
