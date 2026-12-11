#!/usr/bin/env python3
"""The local leg's named transport (venue-parity census
3.3 + 2.9): a manifest transport declaration for local
jobs, resolved at dispatch in the Colab declaration's
shapes, and the record stamp every local birth carries.

Branch-on-origin is the ruled default venue transport,
but on the local leg it lived inside each job's run.sh —
no runner declaration, no stamp, no byte accounting.
Here the declaration is the manifest's, in
manifest_shape's parse: {kind: "branch", repo, branch,
sha} drives a runner-owned clone step before the job's
launch (the Colab leg's prepare_branch discipline over
the local channel: the base-clone substrate ships to the
run dir, fetches the named branch into the run's own
tree, and the echoed HEAD is asserted against the
announced SHA — a mismatch or an unreachable origin
refuses the launch, never a silent fallback); {kind:
"ssh-tree"} names the standing upload form explicitly.
Undeclared, a local job takes that same ssh-tree form —
and its birth stamp names the form actually used, so
transport accounting has one shape across legs.
"""

import shlex

from .foundation import REPO
from .launch import resolve_branch_ctx
from .local_adapter import PutFileError
from .records import save_record


def stamp_for(decl) -> dict:
    """The birth stamp for a local transport declaration:
    the branch form launch.stamp_transport stamps on the
    Colab leg (the declaration, bytes zeroed, no fetch
    size claimed), or the ssh-tree form the run actually
    ships by — named, with its byte accounting, whether
    the manifest declared it or the default took it."""
    if decl is not None and decl.get("kind") == "branch":
        return {**decl, "bytes_moved": 0, "fetch_bytes": None}
    return {"kind": "ssh-tree", "bytes_moved": 0}


def drive_branch(rec: dict, decl: dict, target, adapter) -> "str | None":
    """The runner-owned branch drive for a local launch:
    resolve the declaration against the repos registry
    (launch.resolve_branch_ctx — an unknown key fails
    here, holding nothing launched), ship the base-clone
    substrate into the run dir, and run it against the
    run's own tree; the substrate refuses a fetched tip
    that differs from the announced SHA, and the echoed
    HEAD is asserted here as well, the Colab drive's
    double proof. On success the record's transport
    carries the dest and asserted head and the
    substrate's bytes join bytes_moved, and the record
    saves. Returns an error string, or None."""
    err, ctx = resolve_branch_ctx(decl, None)
    if err is not None:
        return err
    run_id = rec["run_id"]
    base = f"runs/{run_id}"
    substrate = REPO / "sync" / "base_clone.sh"
    try:
        r = adapter.exec(target, f"mkdir -p ~/{base}", timeout=90)
        if r.returncode != 0:
            return f"branch transport: venue mkdir failed: {r.stderr.decode(errors='replace').strip()[-200:]}"
        adapter.put_file(target, f"{base}/base_clone.sh", substrate.read_bytes())
    except (OSError, PutFileError) as exc:
        return f"branch transport: {exc}"
    # The $HOME paths are the runner's own construction
    # (a minted run id, the registry's dest) and stay bare
    # so the shell expands them; the declaration's and
    # registry's values are quoted as data.
    cmd = (
        f"bash $HOME/{base}/base_clone.sh "
        f"{shlex.quote(ctx['clone_url'])} $HOME/{base}/{ctx['dest']} "
        f"{shlex.quote(decl['branch'])} {shlex.quote(decl['sha'])}"
    )
    try:
        r = adapter.exec(target, cmd, timeout=1800)
        out = r.stdout.decode(errors="replace")
    except OSError as exc:
        return f"branch transport: the clone drive did not answer: {exc}"
    head = None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) > 3 and parts[:3] == ["base", "clone", "at"]:
            head = parts[3]
    if head is None:
        return f"branch transport: fetch of {decl['branch']} ({decl['repo']}) did not land: {out.strip()[-300:]}"
    if head != decl["sha"]:
        return f"branch transport: base clone HEAD {head} != announced sha {decl['sha']} for {decl['branch']} ({decl['repo']})"
    rec["transport"].update(dest=ctx["dest"], head=head)
    rec["transport"]["bytes_moved"] = rec["transport"].get("bytes_moved", 0) + substrate.stat().st_size
    save_record(rec)
    return None
