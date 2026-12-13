#!/usr/bin/env python3
"""The launch front end: flag and claim resolution, the
daemonize form, manifest and shape settlement, the
run-record claim (resume / adopt / first save), seed and
transport setup, and lease acquire — everything before the
launch window (execute.execute), which it hands a ctx dict.
The union (--union/--check-path), envelope (--envelope),
and sealed forms ride this front end in the local entry's
own shapes (local_union's payload and refusals,
envelope_dispatch's composition over this entry's seams,
local_seal's open for a sealed job's bytes).
"""

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import envelope as envelope_leaf
from .claims import JobDiverged, JobUnsealed, ManifestUnreadable, adopt, attach_verdict, load_manifest, option_like_refusal, spawn_daemon, stamp_takeover
from .entry_dispatch import VenueIndeterminate, resolve_job
from . import routecheck as _routecheck
from .execute import close_launch_failure, execute
from .foundation import JOBS, LOCAL_JOBS, REPO, RUNS, TOKEN, colab, lease, mirror, now, repo_registry, staged_write
from .launch import build_seed_ctx, orphan_notes, transport_setup
from .local_seal import open_for_dispatch as seal_open_for_dispatch
from .local_union import clone_src, stage_constituents, union_payload
from .envelope_errors import envelope_payload_error as _envelope_payload_error, envelope_results_error as _envelope_results_error
from .manifest_form import form_error as _manifest_form_error, inject_form_defaults
from .manifest_shape import form_local_entries, heartbeat_max_age_of, heartbeat_of, manifest_base, manifest_entry_path, parse_transport, pin_resolution_error, preflight_error, script_field_error, seal_entry_for, sealed_module, staged_uploads, timeout_s_of
from .repeatcheck import dispatch_gate as _repeat_dispatch_gate
from .payload_clone import payload_error, payload_fire_error
from .pull import normalize_manifest_outputs
from .records import claim_first_save, load_run_record, mark_terminal, save_record, shard_stamp_from_env
from .replace import acquire_session, record_pin
from .results_form import home_repo_key, resolve_results, results_error, results_fire_error, stamp_results, stamp_results_pull
from .venue_actuate import load_state as _venue_load_state
from .held import hold_reading as _hold_reading, name_exit_session as _held_name_exit_session, park_and_save as _park_held, resume_outcome as _held_resume_outcome, saturation_reading as _held_reading, spawn_held_daemon as _spawn_held_daemon
from .placement import bind_session as _bind_session, choose_face as _placement_choose_face, failover_face as _placement_failover_face, fire_face as _placement_fire_face, record_refusal as _record_placement_refusal
from .payloadcheck import refusal_for_uploads as _payload_refusal_for_uploads
from .venue_actuate import share_for as _venue_share_for

def _envelope_fail(message: str) -> int:
    """envelope_dispatch's fail seam for this entry: the
    local entry's shape (the refusal on stderr, exit 2)."""
    print(f"venue-run: {message}", file=sys.stderr)
    return 2


def launch(args: list[str]) -> int:
    # Flags travel in pairs and may sit on either side of the job
    # name — extract them first and take the first remaining token
    # as the job. (Job-first-only parsing read a leading --caller
    # as a job name; it bit a consumer following shorthand in a
    # message.)
    resume = caller_flag = session_flag = envelope_flag = repeat_override = None
    seed_flag = detach_flag = daemonize_flag = False
    union_values: list[str] = []
    check_paths: list[str] = []
    extra_args = []
    positional = []
    i = 0
    while i < len(args):
        if args[i] == "--":
            # Everything after -- is the job's own argv (the repo
            # selection seam: env-build -- --repo <id> reaches
            # env_build.sh without a manifest per repo).
            extra_args = args[i + 1:]
            break
        if args[i] == "--seed":
            seed_flag = True
            i += 1
        elif args[i] == "--detach":
            detach_flag = True
            i += 1
        elif args[i] == "--daemonize":
            daemonize_flag = True
            i += 1
        elif args[i] == "--resume" and i + 1 < len(args):
            resume = args[i + 1]
            i += 2
        elif args[i] == "--caller" and i + 1 < len(args):
            caller_flag = args[i + 1]
            i += 2
        elif args[i] == "--session" and i + 1 < len(args):
            session_flag = args[i + 1]
            i += 2
        elif args[i] == "--union" and i + 1 < len(args):
            union_values.append(args[i + 1])
            i += 2
        elif args[i] == "--check-path" and i + 1 < len(args):
            check_paths.append(args[i + 1])
            i += 2
        elif args[i] == "--envelope" and i + 1 < len(args):
            envelope_flag = args[i + 1]
            i += 2
        elif args[i] == "--repeat-override" and i + 1 < len(args):
            repeat_override = args[i + 1]
            i += 2
        else:
            positional.append(args[i])
            i += 1
    if envelope_flag is not None:
        # The grouped envelope form: the composition is
        # envelope_dispatch's, shared with the local entry;
        # this entry's seams name the Colab venue and hand
        # the completed composition to the Colab launch leg
        # (colab_envelope). The envelope names the whole
        # dispatch — no other form rides it.
        if positional:
            print("venue-run: --envelope names the whole dispatch; a job positional does not ride it", file=sys.stderr)
            return 2
        if union_values or check_paths:
            print("venue-run: --union does not ride an envelope dispatch", file=sys.stderr)
            return 2
        if resume or seed_flag or daemonize_flag:
            print("venue-run: --envelope names the whole dispatch; a resume, seed, or daemon form does not ride it", file=sys.stderr)
            return 2
        # The channel verdict binds the envelope form too
        # (consolidation C7): dispatch reads it here, before
        # the composition, for the pin the invocation names —
        # no fire form skips dispatch's own channel read.
        if session_flag is not None:
            _env_var = Path(os.environ.get("VENUE_RUNNER_VAR", REPO / "var"))
            _env_channel = _routecheck.channel_refusal(
                session_flag, var_dir=_env_var, runs_dir=RUNS)
            if _env_channel is not None:
                print(f"venue-run: {_env_channel}", file=sys.stderr)
                return 2
        from .colab_envelope import declared_capacity as _envelope_capacity
        from .colab_envelope import launch_grouped as _launch_grouped
        from .envelope_dispatch import dispatch as _envelope_dispatch

        envelope_seams = {
            "fail": _envelope_fail,
            "envelope": envelope_leaf,
            "jobs_dir": JOBS,
            "repo": REPO,
            "load_manifest": load_manifest,
            "manifest_unreadable": ManifestUnreadable,
            "preflight_error": preflight_error,
            "results_error": _envelope_results_error,
            "payload_error": _envelope_payload_error,
            "staged_uploads": staged_uploads,
            "form_local_entries": form_local_entries,
            "heartbeat_of": heartbeat_of,
            "heartbeat_max_age_of": heartbeat_max_age_of,
            "lease": lease,
            "sealed": sealed_module(),
            "save_record": save_record,
            "claim_first_save": claim_first_save,
            "mark_terminal": mark_terminal,
            "now": now,
            "caller_env": os.environ.get("VENUE_CALLER"),
            "venue": "colab",
            "declared_capacity": _envelope_capacity,
            "launch_grouped": _launch_grouped,
        }
        envelope_flags = {
            "caller": caller_flag,
            "detach": detach_flag,
            "pin_session": session_flag if session_flag is not None else os.environ.get("VENUE_RUN_SESSION"),
        }
        return _envelope_dispatch(envelope_flag, envelope_flags, envelope_seams)
    if not positional:
        print("usage: venue-run <job-name> [--resume RUN_ID] [--caller TAG] [--seed] [--detach] [--daemonize] [--session NAME] [--union BRANCH=SHA ...] [--check-path PATH ...] [-- <job args>...]", file=sys.stderr)
        return 2
    job_name = positional[0]
    # Option-like names refuse at parse, before any record
    # is written (claims.option_like_refusal).
    refusal = option_like_refusal(job_name, resume)
    if refusal is not None:
        print(f"venue-run: {refusal}", file=sys.stderr)
        return 2
    # Union form (the local entry's union dispatch, ported):
    # the payload validates here, before any dispatch work —
    # the daemonize pre-claim included — in the local form's
    # own shapes (local_union.union_payload): at least two
    # BRANCH=SHA constituents and at least one check path.
    union = None
    if union_values or check_paths:
        union_result = union_payload(union_values, check_paths)
        if union_result is not None:
            union, union_error = union_result
            if union_error is not None:
                print(f"venue-run: {union_error}", file=sys.stderr)
                return 2
        if resume:
            print("venue-run: --union does not ride a resume dispatch", file=sys.stderr)
            return 2
    if daemonize_flag and not os.environ.get("VENUE_RUN_DAEMON_CHILD"):
        # --daemonize: the fire must survive its firing context.
        # A fire ridden through a bounded context — the
        # scheduler ops route is the standing specimen — dies
        # with that context twice over: the child inherits the
        # context's output pipes, so the context cannot complete
        # while the child lives; and the context's timeout
        # cleanup kills its whole process group (ops.py's
        # killpg on timeout), the merely-nohup'd runner
        # included — proven by the daemon-proof run, which
        # outlived its op's timeout kill and completed. The
        # daemon form separates both, and claims single-flight
        # (claims.py): the parent claims the record itself, in
        # the claiming state, BEFORE spawning the child in its
        # own session — the run is pollable from the instant
        # the parent prints, and an unadopted claim's loss
        # becomes decidable at its deadline.
        if resume:
            # The daemonize-resume combination (held-state
            # plan, step 2): the held fire. The parent
            # verifies the named record stands held and
            # spawns the child (held.spawn_held_daemon); the
            # child adopts the record and re-reads the
            # predicate at fire time, in the resume branch
            # below. Any other pairing refuses at the
            # verification, named: only a held record may be
            # fired this way.
            try:
                claimed, log_path = _spawn_held_daemon(job_name, args, resume)
            except ValueError as exc:
                print(f"venue-run: {exc}", file=sys.stderr)
                return 2
            except Exception as exc:
                print(f"venue-run: held fire failed for {job_name}: {exc}", file=sys.stderr)
                return 1
            print(json.dumps({"run_id": claimed, "state": "held", "log": log_path}))
            return 0
        # The pre-claim resolves the manifest through the
        # entry classification's own rule (entry_dispatch.
        # resolve_job over both adapter trees, a declared
        # venue deciding a name both trees hold) — never the
        # Colab tree alone: a local-only name daemonizes
        # against its local manifest, and a name both trees
        # hold claims against the tree the child's own routing
        # will dispatch from, so the claim's venue and the
        # execution agree by construction. (The Colab-tree-only
        # resolution refused every local-only name outright and
        # claimed peel4 against the Colab manifest, stamping
        # the claim "colab".)
        try:
            kind, manifest_path = resolve_job(
                job_name, {"local_jobs": LOCAL_JOBS, "colab_jobs": JOBS},
                explicit_kind="colab" if session_flag is not None else None)
        except VenueIndeterminate as exc:
            # A dual-plant job with no declared venue and no
            # explicit kind named refuses by name (entry_
            # dispatch's rule), never a silent re-route to
            # either kind's manifest.
            print(f"venue-run: {exc}", file=sys.stderr)
            return 2
        if kind is None:
            print(f"no job manifest for {job_name}: neither adapter tree holds it (looked in {LOCAL_JOBS} and {JOBS})", file=sys.stderr)
            return 2
        try:
            claimed, log_path = spawn_daemon(job_name, args, manifest_path, venue=kind)
        except Exception as exc:
            print(f"venue-run: daemonize pre-claim failed for {job_name}: {exc}", file=sys.stderr)
            return 1
        print(json.dumps({"run_id": claimed, "state": "daemonized", "log": log_path}))
        return 0
    manifest_path = JOBS / job_name / "job.json"
    try:
        job = load_manifest(manifest_path)
    except (JobDiverged, JobUnsealed) as exc:
        # The load's dispatch-state refusals (the tracked-state
        # and seal-population guards, claims.load_manifest):
        # pre-dispatch validation refusals, exit 2.
        print(f"venue-run: {exc}", file=sys.stderr)
        return 2
    except ManifestUnreadable as exc:
        print(f"no job manifest at {manifest_path}" if exc.missing else f"venue-run: {exc}", file=sys.stderr)
        return 2 if exc.missing else 1
    # Pre-dispatch validation (wall-clock plan, step 2): the
    # one pass, settled at load before any session work —
    # the field shapes (uploads / args entries that are not
    # plain strings refuse loudly, naming the field and the
    # entry; the shapes have no tolerance semantics, and
    # discovering that mid-launch cost a consumer a crashed
    # run), the transport declaration, the script field, the
    # shape's resolvability (named in the manifest or the
    # config's default — the catalog check below still
    # settles membership, through the CLI), the declared
    # files' presence, the caller claim's registration, and
    # the branch pin's resolution against the source repo.
    # A defect refuses named, in seconds, with no run record
    # written; nothing below discovers a manifest defect
    # holding a session. Outputs normalize after the pass.
    claim_raw = caller_flag if caller_flag is not None else job.get("caller")
    field_err = script_field_error(job)
    if field_err is None and not (job.get("shape") or lease.default_shape(REPO)):
        field_err = "manifest names no shape and config/lease.json names no default_shape"
    script = job.get("script")
    # Sealed form (the local entry's seal, ported): a job
    # standing in the sealed register dispatches from its
    # blob, never from plaintext — the preflight reads the
    # blob's presence and exempts the register's files from
    # the declared-files check; the open itself rides
    # local_seal.open_for_dispatch below.
    sealed_mod = sealed_module()
    seal_entry = seal_entry_for(job_name, REPO)
    if union is not None or seal_entry is not None:
        # The grouped (union) and sealed forms carry their
        # payload as a manifest-local set, as the local
        # entry's forms do (manifest_shape.form_local_entries):
        # an entry naming a file that stands beside the
        # manifest re-bases to its manifest-local name before
        # the pass, so the presence verdicts, the union
        # staging, and the launch window resolve the job's
        # files in the one way the forms consume them.
        form_local_entries(job, manifest_path.parent, sealed=seal_entry is not None)
        script = job.get("script")
    # Job-form admission (manifest v1, stall-cure step 2):
    # the form contract's defaults are injected here, at
    # admission, where a default exists (the footprint's
    # pool fields, a progress contract the job's own
    # declarations already evidence) — the notes ride the
    # manifest's load-time note list like the loader's
    # own conversions, and the form verdict itself enters
    # the preflight pass below as a settled string.
    _form_notes = inject_form_defaults(job)
    if _form_notes:
        job.setdefault("manifest_notes", []).extend(_form_notes)
    script_path = manifest_entry_path(job, script, venue_root=REPO) if isinstance(script, str) and script else None
    if seal_entry is not None and isinstance(script, str) and script:
        script_path = manifest_path.parent / (Path(script).name + ".sealed")
    preflight = preflight_error(
        job,
        script_path=script_path,
        uploads_base=manifest_base(job, REPO),
        claim_error=lease.caller_claim_error(REPO, flag=claim_raw, env=os.environ.get("VENUE_CALLER")),
        shape_error=field_err,
        pin_error=pin_resolution_error(parse_transport(job), repo=REPO, repo_registry=repo_registry),
        payload_error=payload_fire_error(job, repo=REPO, repo_registry=repo_registry),
        form_error=_manifest_form_error(job, job_name),
        results_error=results_fire_error(job, claim_raw or os.environ.get("VENUE_CALLER"), repo=REPO, repo_registry=repo_registry),
        sealed_files={f["name"] for f in seal_entry["files"]} if seal_entry else (),
    )
    if preflight:
        print(f"venue-run: job {job_name}: {preflight}", file=sys.stderr)
        return 2
    # Payload leg (payload-check semantics, tracked): a
    # declared upload leg singular over the channel cap,
    # with no partition form or transfer routing on the
    # job's face, refuses here — priced at dispatch.
    _payload_refusal = _payload_refusal_for_uploads(job, manifest_base(job, REPO))
    if _payload_refusal:
        print(f"venue-run: job {job_name}: {_payload_refusal}", file=sys.stderr)
        return 2
    script_bytes = None
    sealed_upload_bytes: dict = {}
    if seal_entry is not None and isinstance(script, str) and script:
        opened = seal_open_for_dispatch(
            job_name,
            seal_entry,
            Path(script).name,
            manifest_path.parent,
            {"sealed": sealed_mod, "repo": REPO},
        )
        if opened["error"] is not None:
            print(f"venue-run: {opened['error']}", file=sys.stderr)
            return 2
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
    if union is not None:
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
        stage_error = stage_constituents(
            job_name, union, seen, union_staged, lambda: clone_src(REPO)
        )
        if stage_error is not None:
            print(f"venue-run: {stage_error}", file=sys.stderr)
            return 2
    normalize_manifest_outputs(job)
    # Caller claim: flag over the manifest's caller key over
    # $VENUE_CALLER; its registration settled in the pass above.
    caller = lease.resolve_caller(REPO, flag=claim_raw, env=os.environ.get("VENUE_CALLER"))
    # Session pin: flag over the env seam, mirroring the caller
    # claim's precedence. A pin names the lease this run must
    # adopt (acquire refuses pin-unavailable, never substitutes).
    pin_session = session_flag if session_flag is not None else os.environ.get("VENUE_RUN_SESSION")
    # Venue-state saturation leg (venue-state mechanism,
    # step 4; held-state plan, step 1): a fresh fire to a
    # saturated venue is parked in its record as held —
    # the reading taken here, the park landing at the
    # claim below, the record born held.
    _var_dir = Path(os.environ.get("VENUE_RUNNER_VAR", REPO / "var"))
    _hold = None if resume else _hold_reading(_var_dir, pin_session, now_epoch=time.time())
    if not resume:
        # Placement leg (route-check semantics, tracked):
        # the fire's placement face is composed once here
        # and stamped on the record at birth below; a
        # refusal-grade verdict refuses here, before any
        # upload or claim, its face in the refusal store.
        if pin_session:
            _placement, _route_refusal = _placement_fire_face(
                pin_session, var_dir=_var_dir, runs_dir=RUNS, now_epoch=time.time()
            )
            if _route_refusal:
                # The pin's one failover (consolidation C6):
                # a refusal on the named target fails over
                # once to the next live venue that validates
                # at fire time — shape included, read from
                # the sessions' declared-shape faces and the
                # job's own shape (or the config default it
                # will resolve to below). Only a fleet-wide
                # refusal — no venue validating — is
                # terminal, and its line says so.
                _placement, _route_refusal = _placement_failover_face(
                    _placement, var_dir=_var_dir, runs_dir=RUNS,
                    now_epoch=time.time(),
                    required_shape=job.get("shape") or lease.default_shape(REPO),
                    shapes=_routecheck.session_shapes(var_dir=_var_dir) or None,
                )
                if not _route_refusal:
                    pin_session = _placement.get("resolved") or _placement.get("target")
        else:
            # An unnamed fire is machinery-chosen, never
            # unplaced: power-of-two-choices over the load
            # face (placement.choose_face) names the session
            # the fire adopts — the pin below IS that choice.
            _placement = _placement_choose_face(
                var_dir=_var_dir, runs_dir=RUNS, now_epoch=time.time(), tree=job_name
            )
            _route_refusal = None
            if _placement.get("resolved"):
                pin_session = _placement["resolved"]
        if _route_refusal:
            _record_placement_refusal(_placement, _route_refusal, job=job_name, caller=caller)
            print(f"venue-run: job {job_name}: {_route_refusal}", file=sys.stderr)
            return 2
        # The channel verdict, read by dispatch itself
        # (consolidation C7): whatever form composed the
        # placement above — pinned, failed-over, or
        # machinery-chosen — the target the fire will bind
        # is channel-read here, once. A convicted channel
        # refuses at dispatch, naming the channel, instead
        # of the fire dying at run-dir create on it. (The
        # daemonize form reads the same verdict at its
        # pre-claim, placement_preclaim's channel leg.)
        if pin_session:
            _channel = _routecheck.channel_verdict(
                pin_session, var_dir=_var_dir, runs_dir=RUNS)
            if _channel["verdict"] == "CONVICTED":
                _chan_block = {"form": "channel", "target": _channel["target"],
                               "verdict": "CONVICTED",
                               "evidence": _channel["evidence"],
                               "resolved": _channel["resolved"],
                               "session": None}
                _record_placement_refusal(
                    _chan_block, _channel["refusal"], job=job_name, caller=caller)
                print(f"venue-run: job {job_name}: {_channel['refusal']}", file=sys.stderr)
                return 2
    _repeat_verdict = None
    if not resume:
        # Repeat-failure leg (repeat-check semantics,
        # tracked): a fresh fire standing convicted by
        # executed failures in the record store refuses
        # here, before any upload or claim; change
        # evidence admits it as a half-open probe and an
        # override admits one fire — both stamped on the
        # record at birth below (repeatcheck.dispatch_gate
        # composes verdict, override, and refusal). A
        # resume is a continuation, never a re-fire.
        _repeat_block = lease.load_config(REPO).get("repeat_refusal")
        _repeat_verdict, _repeat_override, _repeat_refusal = _repeat_dispatch_gate(
            job_name, {**job, "extra_args": extra_args}, runs_dir=RUNS,
            config=_repeat_block if isinstance(_repeat_block, dict) else None,
            target_venue="colab", target_session=pin_session,
            override_reason=repeat_override)
        if _repeat_refusal is not None:
            print(f"venue-run: job {job_name}: {_repeat_refusal}", file=sys.stderr)
            return 2
    if not TOKEN.exists() and not os.environ.get("COLAB_BIN"):
        print("venue-run: STAGED — no colab login yet. Run ops/bootstrap_local.sh, then the one-time login (see README).", file=sys.stderr)
        return 2

    mirror("restore")

    # A manifest may name its shape; otherwise the config's
    # default_shape is the only fallback — no shape is hardcoded
    # here.
    shape_id = job.get("shape") or lease.default_shape(REPO)
    shapes = lease.catalog_shapes(REPO, colab)
    if not shape_id or shape_id not in shapes:
        print(f"venue-run: job {job_name} names no usable shape (manifest shape or config default_shape required)", file=sys.stderr)
        return 2
    shape = shapes[shape_id]
    # A daemonized fire's parent mints the id and hands it to
    # the child through the env (see --daemonize above); the
    # claim below suffixes it on a collision exactly as for a
    # self-minted id.
    daemon_id = os.environ.get("VENUE_RUN_ID") if os.environ.get("VENUE_RUN_DAEMON_CHILD") else None
    run_id = resume or daemon_id or f"{job_name}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    rec = None
    if resume:
        # A resume continues the run on disk: its launch facts
        # (started_at above all) are the run's history, never
        # re-stamped — the resume adds its own facts alone.
        prior = RUNS / f"{run_id}.json"
        if prior.exists():
            rec = load_run_record(run_id)
            if rec is None:
                # A torn prior (a flap-killed fire's 0-byte
                # record) holds nothing to preserve: the resume
                # starts the run fresh.
                print(f"venue-run: prior record for {run_id} is unreadable (torn); starting fresh", file=sys.stderr)
            else:
                # Single-flight (claims.py): a resume attaches
                # to a possibly-live execution and never
                # relaunches it; only a decidable-lost claim
                # proceeds, stamped as a takeover.
                attach = attach_verdict(rec)
                if attach is not None:
                    print(json.dumps({"run_id": run_id, **attach}))
                    return 0
                if rec.get("state") == "claiming":
                    stamp_takeover(rec)
                if rec.get("state") == "held":
                    # The held exits (held-state plan;
                    # Decision 3): held.resume_outcome composes
                    # them — the fire-time re-read governs, a
                    # saturating reading re-holds, the terminal
                    # bound closes failed, a clearing reading
                    # proceeds exit-stamped; the pin is the
                    # hold's target, a re-placement excepted.
                    _held_child = bool(daemon_id) and daemon_id == run_id
                    _kind, _payload = _held_resume_outcome(
                        rec, _var_dir, child=_held_child,
                        directive=os.environ.get("VENUE_RUN_HELD_EXIT"),
                        now_epoch=time.time(), read_at=now())
                    if _kind == "refuse":
                        print(f"venue-run: {_payload}", file=sys.stderr)
                        return 2
                    if _kind == "reheld":
                        print(json.dumps(_payload))
                        return 0
                    if _kind == "terminal":
                        # The close acts on the record as the
                        # composition left it, not this load.
                        rec = load_run_record(run_id) or rec
                        close_launch_failure(rec, _payload, "held terminal bound")
                        print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
                        return 1
                    rec = _payload
                    held_admission = _held_child
                    _held_exit = (rec.get("hold") or {}).get("exit") or {}
                    if pin_session is None and _held_exit.get("via") != "re-placement":
                        pin_session = (rec.get("hold") or {}).get("target")
                # A resurrected run announces its NEW terminal state
                # afresh: the sweep's orphan event is history.
                rec.pop("terminal_event_state", None)
                rec.pop("terminal_event_at", None)
                # A run that already launched keeps its launched
                # state across a resume (re-stamping "starting"
                # leaves confirmed-launch facts under a pre-launch
                # state when the resume dies before its own
                # launch); its own launch re-stamps "running".
                if rec.get("state") in ("polling", "running"):
                    rec.update(resumed=True, resumed_at=now())
                else:
                    rec.update(state="starting", resumed=True, resumed_at=now())
                # The driver stamp follows the execution: this
                # resume is the driver now — the sweep's
                # daemon-orphan test reads the stamp as the
                # driver's identity, and the dead daemon's pid
                # must not condemn a run a live resume is driving
                # (claims.stamp_takeover, same for the claim path).
                if rec.get("daemon_child_pid") is not None:
                    rec["daemon_child_pid"] = os.getpid()
    preclaimed = held_admission = False
    if rec is None and daemon_id:
        # A daemonized child adopts its parent's pre-claim
        # (claims.py) instead of claiming for itself.
        rec = adopt(run_id, shape_id)
        preclaimed = rec is not None
    if rec is None:
        # The venue is stamped explicitly at birth, as the
        # local entry stamps its own: records._prepare's
        # setdefault survives only as the backstop for
        # records born before the stamp — a living birth
        # path that leaned on it stamped this package's
        # identity onto a claim built for another venue
        # (the peel4 mis-stamp class).
        rec = {"run_id": run_id, "job": job_name, "shape": shape_id, "state": "starting", "started_at": now(), "resumed": bool(resume), "venue": "colab"}
        # The shard stamp: a fire carrying the VENUE_SHARD_*
        # trio stamps its coordinates on the record at
        # creation; a defective trio raises here, before
        # any claim, rather than half-applying.
        _shard_stamp = shard_stamp_from_env(os.environ)
        if _shard_stamp is not None:
            rec.update(_shard_stamp)
    if caller:
        rec["caller"] = caller
    if seal_entry is not None:
        # The sealed stamp, as a local birth stamps it: the
        # run dispatched from the register's blob, and the
        # record says so.
        rec["sealed"] = True
    if not resume:
        rec["placement"] = _placement
    if resume or preclaimed:
        save_record(rec)
    else:
        # A fresh launch claims its id with this first save:
        # a same-second parallel launch of the same job gets
        # the next suffix instead of absorbing this run's
        # record (claim_first_save).
        run_id = claim_first_save(rec)
    if _hold is not None:
        _park_held(rec, _hold[1], state_key=_hold[0], target=pin_session, held_at=now())
        print(json.dumps({"run_id": run_id, "state": "held", "hold": rec["hold"]}))
        return 0
    # The share stamp (venue-state mechanism, step 4): the
    # job's parallelism share, sized from the venue-state
    # surface against the shape's declared cores, recorded
    # on the run record. The launch window stamps it into
    # the run environment as GATE_WORKERS (execute's seam).
    if union is not None:
        # The constituents stamp, as a local union birth stamps it.
        rec["constituents"] = union["constituents"]
    _share_key = pin_session or "colab"
    rec["share"] = _venue_share_for(
        _venue_load_state(_var_dir, _share_key),
        shape.get("cores"),
        now_epoch=time.time(),
        # The gate class is known exactly where the fire
        # carries the gate form (a union/check dispatch),
        # and only there — no other fire's class is guessed.
        gate_class=bool(union_values or check_paths),
    )
    if _repeat_verdict is not None and _repeat_verdict["verdict"] in ("HALF_OPEN", "OVERRIDE"):
        # The probe / override stamp: a fire admitted
        # against a convicted history carries the verdict
        # it was admitted under, so its own terminal
        # record reads as the probe that re-arms or
        # clears the refusal, never as an ordinary fire.
        rec["repeat_check"] = {
            "verdict": _repeat_verdict["verdict"],
            "fingerprint": _repeat_verdict["fingerprint"],
            "basis": _repeat_verdict["basis"],
            "why": _repeat_verdict["why"],
        }
    save_record(rec)
    union_uploads: list = []
    if union_staged:
        # The staged constituents file's local landing for
        # the launch window: the run's var file, shipped
        # through the window's extra uploads.
        union_file = REPO / "var" / f"constituents-{run_id}.json"
        union_file.parent.mkdir(parents=True, exist_ok=True)
        staged_write(union_file, union_staged[0][1])
        union_uploads = [(union_file, union_staged[0][0])]
    # Bundle seed (--seed — env-build's private-repo route): the
    # job's target repo reaches the VM as a snapshot bundle, never
    # as a VM-side clone — a private repo's plain HTTPS clone
    # cannot authenticate on the VM (no credential lives there by
    # design). The bundle is built locally before any session is
    # held, uploaded in the window below, and seeded into the dest;
    # the job then runs with --skip-clone.
    seed_ctx = None
    if seed_flag and not resume:
        seed_err, seed_ctx = build_seed_ctx(extra_args, rec)
        if seed_err is not None:
            close_launch_failure(rec, seed_err, "bundle seed")
            print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
            return 1
        save_record(rec)
    # Transport (branch transport plan): stamp the record's
    # transport, resolve any branch declaration.
    transport, branch_err, branch_ctx = transport_setup(rec, job, seed_ctx)
    if branch_err is not None:
        close_launch_failure(rec, branch_err, "branch transport")
        print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
        return 1
    # Results: stamp the record's results face beside
    # the transport stamp — the declaration the preflight
    # resolved, in its form: the branch form with the
    # registry entry's clone URL the venue-side push
    # rides, or the declared-pull form on its face.
    _results_registry = repo_registry.load_local_registry(REPO)
    _results_decl, _results_source = resolve_results(job, rec.get("caller"), _results_registry, home_repo=home_repo_key(REPO, _results_registry))
    if _results_decl is not None:
        if _results_decl.get("route") == "pull":
            # The declared-pull form stamps on its face:
            # no registry entry, no clone URL, no push
            # spec — nothing is published for the run.
            stamp_results_pull(rec, _results_source)
        else:
            _repo_id, _results_entry = repo_registry.get_entry(_results_registry, _results_decl["repo"])
            stamp_results(rec, job, _results_decl, _results_source, _results_entry["clone_url"])
        save_record(rec)
    try:
        usage_before = colab("usage", timeout=120).stdout.strip()
    except subprocess.TimeoutExpired:
        # Accounting context only — never a dead launcher.
        usage_before = ""
    # Lease model (sync/lease/): adopt-or-acquire the shared session and
    # leave it up at the end; the reaper owns its lifecycle.
    use_lease = bool(lease.load_config(REPO).get("enabled"))
    if detach_flag and not use_lease:
        # --detach leaves the job running with no poller; the
        # lease-disabled fallback's per-run session is stopped by
        # the poller's own finally, so a detached launch there
        # would kill the job it just started.
        close_launch_failure(rec, "--detach requires the lease path (lease.enabled); the fallback per-job session dies with the poller", "--detach lease-path refusal")
        print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
        return 2
    if pin_session and not use_lease:
        # A pin names a lease; the fallback's per-run session is
        # run-named, so there is nothing to pin to.
        close_launch_failure(rec, "--session requires the lease path (lease.enabled); the fallback per-job session is run-named", "--session lease-path refusal")
        print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
        return 2
    if pin_session is None and use_lease and rec is not None:
        # A resume keeps its recorded lineage: the session the
        # launch actually bound (replace.record_pin) is this
        # fire's pin when the caller names none — never a
        # fresh per-invocation resolution, and never the
        # record's re-stampable current binding.
        pin_session = record_pin(rec)
    session = run_id  # the lease-disabled fallback's per-run session
    if use_lease:
        if pin_session:
            rec["session_pin"] = pin_session
        # The window floor the acquire ranks by: this job's
        # timeout, capped at an hour — the floor only keeps a
        # fire off a lease in its final hour.
        window_floor_s = min(timeout_s_of(job), 3600)
        got = acquire_session(rec, shape_id, caller, pin_session, window_floor_s, resume)
        if got["action"] in ("pin-unavailable", "shape-mismatch") and not resume and pin_session:
            # The pin refusal's one failover, at the acquire
            # seam (consolidation C6): the placement leg's
            # verdict stood, but the lease reads the named
            # session unavailable or shape-mismatched (the
            # T200650Z specimen — a cpu-highram fire pinned
            # to a local-shape session). The fire fails over
            # once to the next live venue that validates the
            # job's shape at fire time and retries the
            # acquire on it; the move is stamped on the
            # record. No validating venue: the original
            # refusal stands terminal — a pin refusal is
            # terminal only on a fleet-wide refusal. (A
            # resume's record-bound pin keeps replace.py's
            # proven-absence failover, untouched.)
            _alt = _routecheck.best_alternative(
                var_dir=_var_dir, runs_dir=RUNS, skip=pin_session,
                required_shape=shape_id,
                shapes=_routecheck.session_shapes(var_dir=_var_dir) or None)
            if _alt:
                rec["placement_failover"] = {
                    "from": pin_session, "to": _alt, "verdict": got["action"]}
                pin_session = _alt
                rec["session_pin"] = _alt
                got = acquire_session(rec, shape_id, caller, pin_session, window_floor_s, resume)
        if got["action"] in ("refused-budget", "create-failed", "shape-refused", "shape-mismatch", "caller-start-refused", "unknown-shape", "pin-unavailable"):
            if got.get("probe"):
                rec["bind_probe"] = got["probe"]
            close_launch_failure(rec, json.dumps(got)[:300], "session acquire")
            # E1: if live sessions sit unrecorded at this shape,
            # the refusal may be the record loss talking — name
            # the state and the verb that restores it (stderr).
            for note in orphan_notes(shape_id, shape):
                print(note, file=sys.stderr)
            print(json.dumps({"run_id": run_id, "state": "failed", "lease": got}, indent=2))
            return 1
        rec["lease_action"] = got["action"]
        for key in ("bind_probe", "pin_resolved"):
            if got.get(key):
                rec[key] = got[key]
        if got.get("health_degraded"):
            # Adopted anyway (every candidate was degraded):
            # the record says the launch channel has been
            # failing on this session.
            rec["health_degraded"] = True
        # The lease's session is whatever the acquire created or
        # adopted — a generated name, never a configured one.
        session = _bind_session(rec, got["record"]["session"])
        lease.touch_job(REPO, run_id, session=session)
        save_record(rec)
    if not use_lease:
        _bind_session(rec, session)
        save_record(rec)
        # Session shape gate for the fallback's own `new` below (the
        # lease path is gated inside acquire): a job run is an agent
        # actor unless the env claim says otherwise. A refusal fails
        # the run before any session is created.
        refusal = lease.enforce_session_admission(REPO, shape_id, via="runner", shape=shape, seam="runner", caller=caller, work_class=job.get("work_class"))
        if refusal is not None:
            close_launch_failure(rec, json.dumps(refusal)[:300], "session admission")
            print(json.dumps({"run_id": run_id, "state": "failed", "lease": refusal}, indent=2))
            return 1
    if held_admission:
        # The admission exit names the session the launch
        # bound (Decision 2: it rides the launch exits).
        _held_name_exit_session(rec, session)
        save_record(rec)
    if not resume:
        # Venue-state saturation leg, the acquired session's
        # own file (venue-state mechanism, step 4; held-state
        # plan, step 1): the pre-birth leg reads the fleet's
        # file and a pin's, but the acquire may adopt or
        # create a session neither names — its state file is
        # read here, before the launch window opens. A
        # saturating reading parks the record held: the run
        # un-registers, that session is named the hold's
        # target, and the record's session field clears.
        _reading = _held_reading(
            _venue_load_state(_var_dir, session), now_epoch=time.time()
        )
        if _reading is not None:
            lease.finish_job(REPO, run_id, session=session)
            _bind_session(rec, None)
            _park_held(rec, _reading, state_key=session, target=session, held_at=now())
            print(json.dumps({"run_id": run_id, "state": "held", "hold": rec["hold"]}))
            return 0
    ctx = {
        "job_name": job_name,
        "job": job,
        "run_id": run_id,
        "rec": rec,
        "session": session,
        "shape": shape,
        "seed_ctx": seed_ctx,
        "branch_ctx": branch_ctx,
        "transport": transport,
        "usage_before": usage_before,
        "extra_args": extra_args,
        "detach_flag": detach_flag,
        "use_lease": use_lease,
        "extra_uploads": union_uploads,
        "script_bytes": script_bytes,
        "sealed_upload_bytes": sealed_upload_bytes,
    }
    return execute(ctx)
