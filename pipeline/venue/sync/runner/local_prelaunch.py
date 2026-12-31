#!/usr/bin/env python3
"""The local dispatch's pre-launch composition
(venue-parity census 3.3 / 1.5): the seed argv split,
the seed/branch transport conflict, and the two staging
windows that run after record birth and before the job's
"""


def split_seed_args(argv):
    """Split a --seed invocation's argv for the local
    parse: the seed's own args (--repo / --variant) ride
    after "--", the Colab form's grammar, but the local
    """
    argv = list(argv)
    sep = next((i for i, token in enumerate(argv) if token == "--"), None)
    head = argv[:sep] if sep is not None else argv
    if "--seed" not in head:
        return argv, []
    return head, (argv[sep + 1:] if sep is not None else [])


def transport_conflict(job_name, seed, resume_id, transport_decl):
    """A seed and a branch declaration are two transports
    for one run; the Colab drive refuses the pair
    (resolve_branch_ctx), and so does this leg. A resume
    """
    if seed and resume_id is None and transport_decl is not None and transport_decl.get("kind") == "branch":
        return f"job {job_name}: branch transport: the run declares both a bundle seed (--seed) and branch transport; name one transport"
    return None


def stamp_tenancy(rec, facts):
    """Stamp the run's measured tenancy (venue-refresh
    Step 14): when the facts carry the job's declared
    footprint and a host probe (the host's cores and
    memory, read at placement time), the record gains
    {slots, caps, host} — slots from placement's measured
    formula, caps for the launch's systemd-run scope.
    Absent either input the stamp is skipped, never
    fabricated."""
    footprint = facts.get("footprint")
    probe = facts.get("host_probe")
    if not isinstance(footprint, dict) or not isinstance(probe, dict):
        return
    from . import placement

    slots = placement.measured_slots(
        host_cores=probe.get("nproc"),
        host_mem_bytes=probe.get("mem_total_bytes"),
        footprint=footprint)
    rec["tenancy"] = {
        "slots": slots,
        "caps": placement.resource_caps(footprint),
        "host_cores": probe.get("nproc"),
        "host_mem_bytes": probe.get("mem_total_bytes"),
    }


def run_prelaunch(rec, facts, seams):
    """The staging windows, in launch order: the branch
    drive first (a resumed run keeps its standing clone,
    so the drive is a fresh birth's alone), then the seed
    """
    stamp_tenancy(rec, facts)
    transport_decl = facts["transport_decl"]
    if transport_decl is not None and transport_decl.get("kind") == "branch" and facts["resume_rec"] is None:
        error = seams["drive_branch"](rec, transport_decl, facts["target"], seams["make_adapter"]())
        if error is not None:
            return error
    if facts["seed"] and facts["resume_id"] is None:
        error, seed_ctx = seams["build_seed"](facts["seed_extra_args"], rec)
        if error is None:
            error = seams["stage_seed"](rec, facts["target"], seed_ctx, seams["make_adapter"]())
        if error is not None:
            return error
    return None
