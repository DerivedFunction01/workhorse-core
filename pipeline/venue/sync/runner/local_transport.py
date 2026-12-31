#!/usr/bin/env python3
"""The local leg's named transport (venue-parity census
3.3 + 2.9): a manifest transport declaration for local
jobs, resolved at dispatch in the Colab declaration's
shapes, and the record stamp every local birth carries.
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
    """
    if decl is not None and decl.get("kind") == "branch":
        return {**decl, "bytes_moved": 0, "fetch_bytes": None}
    return {"kind": "ssh-tree", "bytes_moved": 0}


def drive_branch(rec: dict, decl: dict, target, adapter) -> "str | None":
    """The runner-owned branch drive for a local launch:
    resolve the declaration against the repos registry
    (launch.resolve_branch_ctx — an unknown key fails
    """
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
