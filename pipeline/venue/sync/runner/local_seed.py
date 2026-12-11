#!/usr/bin/env python3
"""The local leg's bundle seed (venue-parity census
1.5 / 3.9): a --seed dispatch to a local job stages the
private-repo snapshot the Colab leg's seed path builds —
the same seed context (launch.build_seed_ctx, venue-
agnostic bundle construction over the repos registry),
the same file set shipped (the bundle, its manifest, the
apply script, and the argv module the apply loads), and
the same apply, run in the run dir over the local
channel before the job's own launch steps, verified
against the bundle manifest's tree in the apply's own
output before anything launches. The record's uploads
stamp gains the seed file set, the Colab stamp rule
landed in Batch B (the manifest uploads, plus the seed
file set when a seed window ran), and the seed's bytes
join the transport stamp's bytes_moved, the claim fold
transport_setup performs on the Colab leg.
"""

import json
import shlex
from pathlib import Path

from .foundation import REPO
from .launch import PLATFORM_ARGV, build_seed_ctx
from .local_adapter import PutFileError
from .records import save_record


def build(extra_args, rec):
    """The seed context for a --seed run, built before
    anything is held (launch.build_seed_ctx): (error,
    seed_ctx) — the bundle_seed record stamp is written
    to rec by the builder itself."""
    return build_seed_ctx(extra_args, rec)


def seed_file_names(seed_ctx) -> list:
    """The seed window's shipped file set, in shipped
    order — execute.py's stamp list for the same window:
    the bundle, its manifest, the apply script, and the
    argv module the apply loads beside itself."""
    bundle = seed_ctx["bundle_path"].name
    return [bundle, bundle + ".manifest.json", "apply_bundle_remote.py", "argv.py"]


def stage(rec: dict, target, seed_ctx, adapter) -> "str | None":
    """Ship the seed file set into the run dir and run
    the apply there, before the job's launch steps: the
    bundle lands at the run's own dest under the run dir,
    never a shared one, and the apply's verdict is read
    from its own output — "applied" true and the bundle
    manifest's tree named — exactly the Colab window's
    verification; a seed that does not verify is a failed
    staging, never a job launched against a missing tree.
    On success the record carries the apply's git-identity
    readback beside the intended pair (execute.py's
    stamp), the uploads stamp extended by the seed file
    set, and the seed's bytes in the transport stamp.
    Returns an error string, or None."""
    run_id = rec["run_id"]
    base = f"runs/{run_id}"
    bundle_path = seed_ctx["bundle_path"]
    files = [
        (bundle_path.name, bundle_path),
        (bundle_path.name + ".manifest.json", Path(str(bundle_path) + ".manifest.json")),
        ("apply_bundle_remote.py", REPO / "sync" / "apply_bundle_remote.py"),
        ("argv.py", PLATFORM_ARGV),
    ]
    try:
        r = adapter.exec(target, f"mkdir -p ~/{base}", timeout=90)
        if r.returncode != 0:
            return f"bundle seed: venue mkdir failed: {r.stderr.decode(errors='replace').strip()[-200:]}"
        for name, src in files:
            adapter.put_file(target, f"{base}/{name}", src.read_bytes())
    except (OSError, PutFileError) as exc:
        return f"bundle seed: {exc}"
    ident = seed_ctx.get("git_identity")
    ident_args = ""
    if ident:
        ident_args = f" --user-name {shlex.quote(ident['name'])} --user-email {shlex.quote(ident['email'])}"
    cmd = (
        f"python3 {base}/apply_bundle_remote.py {base}/{bundle_path.name} "
        f"{base}/{seed_ctx['dest']} --origin-url {shlex.quote(seed_ctx['clone_url'])}{ident_args}"
    )
    try:
        r = adapter.exec(target, cmd, timeout=1800)
        out = r.stdout.decode(errors="replace")
    except OSError as exc:
        return f"bundle seed: the apply did not answer: {exc}"
    if '"applied": true' not in out or seed_ctx["manifest"]["tree"] not in out:
        return f"bundle seed: seed did not verify: {out.strip()[-300:]}"
    # The plant's readback verdict rides the apply's JSON;
    # record it beside the intended pair (execute.py's
    # stamp), so the record distinguishes planted from
    # merely meant.
    for line in reversed(out.splitlines()):
        try:
            applied = json.loads(line)
        except (ValueError, json.JSONDecodeError):
            continue
        if isinstance(applied, dict) and "applied" in applied:
            rec["bundle_seed"]["git_identity_result"] = applied.get("git_identity")
            break
    rec["uploads"] = list(rec.get("uploads") or []) + seed_file_names(seed_ctx)
    if isinstance(rec.get("transport"), dict):
        rec["transport"]["bytes_moved"] = rec["transport"].get("bytes_moved", 0) + seed_ctx["manifest"]["bytes"]
    save_record(rec)
    return None
