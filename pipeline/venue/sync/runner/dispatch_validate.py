"""The dispatch front end's pre-dispatch validation and
admission pass (wall-clock plan, step 2), split from
dispatch.py along its phase seam: the one pass, settled
at load before any session work — the field shapes, the
transport declaration, the script field, the shape's
resolvability, the declared files' presence, the caller
claim's registration, and the branch pin's resolution.
A defect refuses named, in seconds, with no run record
written; outputs normalize after the pass.
"""

from pathlib import Path


def admission(ns):
    """The pass over ns's loaded manifest. Returns the
    refusal line to print (after the caller's prefix), or
    None with the admitted state written back into ns:
    script, script_bytes, sealed_upload_bytes,
    union_staged."""
    job = ns["job"]
    job_name = ns["job_name"]
    manifest_path = ns["manifest_path"]
    env = ns["env"]
    repo = ns["repo"]
    lease = ns["lease"]
    claim_raw = ns["caller_flag"] if ns["caller_flag"] is not None else job.get("caller")
    field_err = ns["script_verdict_for"](job)
    if field_err is None and not (job.get("shape") or lease.default_shape(repo)):
        field_err = "manifest names no shape and config/lease.json names no default_shape"
    script = job.get("script")
    # Sealed form (the local entry's seal, ported): a job
    # standing in the sealed register dispatches from its
    # blob, never from plaintext — the preflight reads the
    # blob's presence and exempts the register's files from
    # the declared-files check; the open itself rides
    # local_seal.open_for_dispatch below.
    sealed_mod = ns["sealed_module"]()
    seal_entry = ns["seal_entry_for"](job_name, repo)
    if ns["union"] is not None or seal_entry is not None:
        # The grouped (union) and sealed forms carry their
        # payload as a manifest-local set, as the local
        # entry's forms do (manifest_shape.form_local_entries):
        # an entry naming a file that stands beside the
        # manifest re-bases to its manifest-local name before
        # the pass, so the presence verdicts, the union
        # staging, and the launch window resolve the job's
        # files in the one way the forms consume them.
        ns["form_local_entries"](job, manifest_path.parent, sealed=seal_entry is not None)
        script = job.get("script")
    # Job-form admission (manifest v1, stall-cure step 2):
    # the form contract's defaults are injected here, at
    # admission, where a default exists (the footprint's
    # pool fields, a progress contract the job's own
    # declarations already evidence) — the notes ride the
    # manifest's load-time note list like the loader's
    # own conversions, and the form verdict itself enters
    # the preflight pass below as a settled string.
    _form_notes = ns["inject_form_defaults"](job)
    if _form_notes:
        job.setdefault("manifest_notes", []).extend(_form_notes)
    script_path = ns["manifest_entry_path"](job, script, venue_root=repo) if isinstance(script, str) and script else None
    if seal_entry is not None and isinstance(script, str) and script:
        script_path = manifest_path.parent / (Path(script).name + ".sealed")
    preflight = ns["preflight_error"](
        job,
        script_path=script_path,
        uploads_base=ns["manifest_base"](job, repo),
        claim_error=lease.caller_claim_error(repo, flag=claim_raw, env=env.get("VENUE_CALLER")),
        shape_error=field_err,
        pin_error=ns["pin_resolution_error"](ns["parse_transport"](job), repo=repo, repo_registry=ns["repo_registry"]),
        payload_error=ns["payload_fire_error"](job, repo=repo, repo_registry=ns["repo_registry"]),
        form_error=None if job.get("venue") == "local" else ns["manifest_form_error"](job, job_name),
        results_error=ns["results_fire_error"](job, claim_raw or env.get("VENUE_CALLER"), repo=repo, repo_registry=ns["repo_registry"]),
        sealed_files={f["name"] for f in seal_entry["files"]} if seal_entry else (),
    )
    if preflight:
        return f"job {job_name}: {preflight}"
    # Payload leg (payload-check semantics, tracked): a
    # declared upload leg singular over the channel cap,
    # with no partition form or transfer routing on the
    # job's face, refuses here — priced at dispatch.
    _payload_refusal = ns["payload_refusal_for_uploads"](job, ns["manifest_base"](job, repo))
    if _payload_refusal:
        return f"job {job_name}: {_payload_refusal}"
    script_bytes = None
    sealed_upload_bytes: dict = {}
    if seal_entry is not None and isinstance(script, str) and script:
        opened = ns["seal_open_for_dispatch"](
            job_name,
            seal_entry,
            Path(script).name,
            manifest_path.parent,
            {"sealed": sealed_mod, "repo": repo},
        )
        if opened["error"] is not None:
            return opened["error"]
        script_bytes = opened["script_bytes"]
        # The script's opened bytes are not an upload —
        # unless the manifest declares the script itself
        # among its uploads (a payload whose run script
        # invokes the runner script from the run's upload
        # directory: the raceproof shape). The exclusion
        # then starves the upload leg, which has no other
        # source: the seal removed the plaintext.
        declared_uploads = {
            Path(u).name for u in job.get("uploads") or [] if isinstance(u, str)
        }
        sealed_upload_bytes = {
            name: data
            for name, data in opened["sealed_bytes"].items()
            if name != Path(script).name or name in declared_uploads
        }
    union_staged: list = []
    if ns["union"] is not None:
        # The union's generated constituents file stages
        # here, before any record birth, under the local
        # form's own refusals (local_union.stage_constituents);
        # its bytes ship through the launch window's extra
        # uploads, and the record stamps the constituents
        # below as a local birth does.
        seen = set()
        if isinstance(script, str) and script:
            seen.add(Path(script).name)
        for upload_name in job.get("uploads") or []:
            if isinstance(upload_name, str):
                seen.add(Path(upload_name).name)
        stage_error = ns["stage_constituents"](
            job_name, ns["union"], seen, union_staged, lambda: ns["clone_src"](repo)
        )
        if stage_error is not None:
            return stage_error
    ns["normalize_manifest_outputs"](job)
    ns["seal_entry"] = seal_entry
    ns["script"] = script
    ns["script_bytes"] = script_bytes
    ns["sealed_upload_bytes"] = sealed_upload_bytes
    ns["union_staged"] = union_staged
    ns["claim_raw"] = claim_raw
    return None
