#!/usr/bin/env python3
"""The launch window: session creation on the lease-disabled
fallback, the run's uploads, the seed and branch windows,
the confirmed detached launch, the foreground poll loop and
finalize — under the close-out finally (lease finish /
fallback stop / mirror capture). Takes the front end's ctx
dict (dispatch.launch): job and job_name, the claimed run_id
and its record, the acquired session and shape, the seed /
branch / transport state, usage_before, extra_args, and the
detach / lease flags. Optional ctx keys: script_bytes and
sealed_upload_bytes (a sealed dispatch's opened bytes, which
ship in place of the on-disk files), and extra_uploads —
dispatch-staged (path, dest) pairs beyond the manifest's own
uploads (the union's constituents file, the grouped
envelope's per-constituent files under per-job subdirs).
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from .beat import LaunchBeat
from .foundation import REPO, colab, lease, mirror, now
from .launch import UPLOAD_CHUNK_THRESHOLD_BYTES, build_launch_stamp, drive_branch_window, ensure_run_dir, rewrite_upload_args, run_upload_dir, stamp_transport_span, upload_one, upload_seed_files
from .manifest_shape import heartbeat_max_age_of, heartbeat_of, manifest_entry_path, timeout_s_of
from .payload_clone import drive_payload_leg, parse_payload_sources, payload_leg_face, transfer_leg_face
from .pull import finalize_run, pull_outputs, results_route
from .reader import _absence_grace_s, _launch_age_s, read_reader, register_poll_failure, write_reader
from .records import mark_terminal, save_collector_evidence, save_record, stamp_collector, stamp_consumption
from .warnings import name_warnings


def close_launch_failure(rec: dict, error: str, leg: str) -> None:
    """A launch failure's terminal close, shared by the
    launch window's pre-launch legs (through _fail_prelaunch
    below) and the dispatch front end's own failure legs
    (dispatch's seed and branch setup, its lease-path
    refusals, the acquire / admission / saturation verdicts,
    and the grouped envelope's branch and acquire legs in
    colab_envelope): those legs wrote state="failed"
    directly — no run-terminal outbox event, and no
    consumption stamp, so a failed-launch record read as
    unconsumed forever. The close rides mark_terminal like
    every terminal transition, and stamps consumption in
    the same act: the dispatch's error return to its
    launching caller is the delivery — no payload ran, and
    the caller holds the failure the moment the dispatch
    returns. Each caller keeps its own print and exit code;
    this close is only the record's terminal transition
    and its consumption stamp, the leg naming which
    dispatch leg closed it."""
    mark_terminal(rec, "failed", error=error)
    stamp_consumption(
        rec,
        f"closed by venue-runner: launch failure delivered to caller "
        f"{rec.get('caller')} at dispatch; no payload ran "
        f"(outcome_class {rec.get('outcome_class') or 'launch'}; leg: {leg})",
        collector=rec.get("caller"))


def _fail_prelaunch(rec: dict, error: str, leg: str) -> int:
    """The launch window's pre-launch failure return: the
    shared terminal close (close_launch_failure), then the
    window's own print and exit 1."""
    close_launch_failure(rec, error, leg)
    print(json.dumps({"run_id": rec["run_id"], "state": "failed", "error": error}, indent=2))
    return 1


def _daemon_log_line(rec: dict, note: str) -> None:
    """One phase line to stderr at a launch-window stamp
    site. Under the daemonize form the child's stderr is
    the run's daemon log, whose only other content is the
    final result print — so without these lines the log
    stands at 0 bytes for the whole starting window, and
    a slow window and a dead one read identically there
    (the gold staging seam: three fires' logs at 0 bytes,
    one driver dead and two alive, indistinguishable from
    the log face). The record carries the same facts as
    stamps; the log carries them for the reader who tails
    it. A foreground launch prints them to the operator's
    stderr, beside the dispatch's own notes."""
    print(f"{now()} {rec.get('run_id')} {note}", file=sys.stderr, flush=True)


def execute(ctx: dict) -> int:
    job_name = ctx["job_name"]
    job = ctx["job"]
    run_id = ctx["run_id"]
    rec = ctx["rec"]
    session = ctx["session"]
    shape = ctx["shape"]
    seed_ctx = ctx["seed_ctx"]
    branch_ctx = ctx["branch_ctx"]
    transport = ctx["transport"]
    usage_before = ctx["usage_before"]
    extra_args = ctx["extra_args"]
    detach_flag = ctx["detach_flag"]
    use_lease = ctx["use_lease"]
    detached = False
    staged_paths: list[Path] = []
    # The launch window's beat (beat.LaunchBeat): the
    # heartbeat restamp threaded through every funnel
    # call below, and the guard on the window's witness
    # writes — a transient writer failure on a witness
    # write never kills the window; beat.py carries the
    # semantics, the transient classes, and the clock's
    # pricing.
    _beat = LaunchBeat(rec, lambda r: save_collector_evidence(r, r.get("caller")), _daemon_log_line)

    try:
        if not use_lease:
            _beat()
            new_args = ["new", "-s", session] + lease._session_shape_args(shape)
            r = colab(*new_args, timeout=600)
            if r.returncode != 0 and "already" not in (r.stdout + r.stderr):
                return _fail_prelaunch(rec, (r.stderr or r.stdout).strip()[-300:], "session create")
        script = manifest_entry_path(job, job["script"], venue_root=REPO)

        def _stage_bytes(name: str, data: bytes) -> Path:
            """A dispatch-opened byte stream's local landing
            for the upload window: the run's var staging,
            unlinked the moment its upload lands (the sealed
            form's discipline — opened plaintext never stands
            in the tree, and its only local file is this
            transient staging beside the runner's own var
            material)."""
            path = REPO / "var" / f"staged-{run_id}" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            staged_paths.append(path)
            return path

        script_src = script
        if ctx.get("script_bytes") is not None:
            script_src = _stage_bytes(script.name, ctx["script_bytes"])
        # The remote script lands in the run's own upload
        # directory (launch.run_upload_dir, Step 5): the bare
        # basename was one shared slot per session, and two jobs
        # whose scripts share a basename (every lane's run.py)
        # overwrote each other between upload and launch — a run
        # then executed a foreign payload with its own args
        # (remainder lanes: an eraattr payload ran
        # under a rem20d launch; the run-id-prefixed name that
        # cured it is subsumed by the directory). The payload
        # never names its own slot (the runner invokes it), and
        # the script's directory being the run's directory is
        # what resolves a job script's imports of uploaded
        # modules to its own run's copies.
        remote_script = f"{run_upload_dir(run_id)}/{script.name}"
        # Launch-phase stamps: the window from the
        # record's creation to the state=running save below is
        # minutes of CLI round trips on a loaded session
        # (usage, uploads with verify probes, the seed), and a
        # launcher killed inside it — a caller's client timeout
        # is the recurring case — stranded its record at
        # "starting" with no trace of how far it got, so a slow
        # launch and a dead one read identically. The phase is
        # stamped as the launch advances; a stranded record
        # names its phase.
        rec["launch_phase"] = "uploading"
        _beat.witness_save()
        _daemon_log_line(rec, "phase uploading")

        def _note_upload(name: str) -> None:
            """The window's per-file progress stamp: each
            landed file advances the record's upload_progress
            (the file, the cumulative bytes_moved, the stamp)
            and persists it, so a live-but-retrying window is
            distinguishable from a dead one by reading the
            record alone — until this stamp existed the
            window's accounting persisted only at the launch
            save below, and a window stuck on its first file
            read uploading / bytes_moved 0 forever. The
            sweep's stale-starting settle reads this stamp
            as launcher evidence: a window still landing
            files is never settled."""
            rec["upload_progress"] = {"file": name, "bytes_moved": rec["transport"].get("bytes_moved", 0), "at": now()}
            _beat.witness_save()
            _daemon_log_line(rec, f"uploaded {name} ({rec['transport'].get('bytes_moved', 0)} B cumulative)")
        # A resumed run's window re-entry (window_resume):
        # a leg the prior attempt already verified in the
        # run's own directory is skipped, not replayed, so
        # the re-fire lands as a delta. A fresh fire never
        # constructs the face and consults nothing.
        _resume = None
        # A fresh window's batched verify (upload_batch,
        # item 3): plain legs priced once, verified in two
        # batched probe execs; a resumed window builds none.
        _batch = None
        if rec.get("resumed"):
            from .window_resume import WindowResume

            _resume = WindowResume(rec, session, run_id, _beat, lambda note: _daemon_log_line(rec, note))
        else:
            from .upload_batch import window_batch

            _batch = window_batch(session, job, ctx, script_src, remote_script, run_id, UPLOAD_CHUNK_THRESHOLD_BYTES, heartbeat=_beat)
        # The window's upload accounting for the record's
        # uploads stamp at the launch save below: the
        # manifest-declared uploads plus the seed file set
        # when a seed window ran, in shipped order — the
        # local birth stamp's content rule exactly (the
        # runner script ships as the launch script and is
        # accounted by the launch stamp, never here).
        shipped: list[str] = []
        # The run's remote upload directory first (Step 5):
        # every pre-launch upload below lands inside it, and
        # an upload into a directory that does not exist fails
        # on the far side. One exec, ahead of the uploads.
        err = ensure_run_dir(session, run_id, heartbeat=_beat)
        if err is not None:
            return _fail_prelaunch(rec, err, "run dir")
        # Uploads land in the run's own directory (Step 5),
        # so a concurrent launch's uploads cannot meet them.
        # Nothing in this launch window serializes against
        # another launch on the session (owner ruling:
        # no sync blocker on the venue job path):
        # every piece of state below is the run's own — its
        # upload directory, its clone, its seed dest, its out
        # dir — and its execs ride the funnel independently,
        # so concurrent launches proceed concurrently.
        script_size = script_src.stat().st_size
        if _resume is None or not _resume.skip_if_verified(remote_script, remote_script, script_src):
            err = upload_one(session, script_src, remote_script, run_id, heartbeat=_beat, batch=_batch)
            if err is not None:
                return _fail_prelaunch(rec, f"runner script upload: {err}", "runner script upload")
            rec["transport"]["bytes_moved"] = rec["transport"].get("bytes_moved", 0) + script_size
            _note_upload(remote_script)
        if script_src in staged_paths:
            script_src.unlink(missing_ok=True)
        # Manifest-declared extra uploads land in the run's
        # directory before launch: a shell_job payload names its
        # script in args (--script /content/env_build.sh, which
        # the args rewrite below points at the run's copy) and
        # the registry it reads (/content/repos.json), and
        # neither is the runner script itself. Until this loop
        # existed nothing uploaded them, so env-build's shell_job
        # refused in its first second — a declared
        # upload missing locally fails the run here, never
        # launches a job that cannot run.
        sealed_upload_bytes = ctx.get("sealed_upload_bytes") or {}
        # The payload declaration's legs (payload_clone's
        # form): a declared leg rides its session-side
        # clone/pull into the same slot the transfer would
        # land it in, and the record's payload_legs face
        # names every manifest leg's form as it lands —
        # clone legs and transfer legs alike, so a transfer
        # leg reads as the named exception it is.
        payload_sources = parse_payload_sources(job)
        payload_legs: list = []
        rec["payload_legs"] = payload_legs
        for extra in job.get("uploads", []):
            src = manifest_entry_path(job, extra, venue_root=REPO)
            if src.name in payload_sources and src.name not in sealed_upload_bytes:
                clone_err, clone_info = drive_payload_leg(session, run_id, src.name, payload_sources[src.name], heartbeat=_beat)
                if clone_err is not None:
                    return _fail_prelaunch(rec, f"payload clone failed: {extra}: {clone_err}", "payload clone")
                shipped.append(src.name)
                payload_legs.append(payload_leg_face(src.name, payload_sources[src.name], clone_info))
                _note_upload(src.name)
                continue
            if src.name in sealed_upload_bytes:
                # A register-carried upload of a sealed job:
                # the opened bytes ship in place of the
                # on-disk file (dispatch already refused a
                # plaintext standing beside the register).
                src = _stage_bytes(src.name, sealed_upload_bytes[src.name])
            if not src.is_file():
                return _fail_prelaunch(rec, f"manifest upload missing locally: {extra}", "manifest upload missing locally")
            src_size = src.stat().st_size
            if _resume is None or not _resume.skip_if_verified(f"{run_upload_dir(run_id)}/{src.name}", src.name, src):
                err = upload_one(session, src, src.name, run_id, remote_dir=run_upload_dir(run_id), heartbeat=_beat, batch=_batch)
                if err is not None:
                    return _fail_prelaunch(rec, f"manifest upload failed: {extra}: {err}", "manifest upload")
                rec["transport"]["bytes_moved"] = rec["transport"].get("bytes_moved", 0) + src_size
                _note_upload(src.name)
            if src in staged_paths:
                src.unlink(missing_ok=True)
            shipped.append(src.name)
            payload_legs.append(transfer_leg_face(src.name))
        extra_uploads = ctx.get("extra_uploads") or []
        if extra_uploads:
            # Dispatch-staged files beyond the manifest's own
            # uploads (the union's generated constituents
            # file; the grouped envelope's per-constituent
            # files, addressed under per-job subdirs of the
            # run's upload directory): the subdirs are created
            # first, under the run dir's own discipline, then
            # each file ships through the same verified upload
            # as a manifest upload and joins the window's
            # accounting and the record's uploads stamp.
            from .launch import ensure_run_subdirs

            subdirs = sorted(
                {dest.rsplit("/", 1)[0] for _p, dest in extra_uploads if "/" in dest}
            )
            if subdirs:
                err = ensure_run_subdirs(session, run_id, subdirs, heartbeat=_beat)
                if err is not None:
                    return _fail_prelaunch(rec, err, "staged upload subdirs")
            for extra_src, extra_dest in extra_uploads:
                if _resume is None or not _resume.skip_if_verified(f"{run_upload_dir(run_id)}/{extra_dest}", extra_dest, extra_src):
                    err = upload_one(session, extra_src, extra_dest, run_id, remote_dir=run_upload_dir(run_id), heartbeat=_beat, batch=_batch)
                    if err is not None:
                        return _fail_prelaunch(rec, f"staged upload failed: {extra_dest}: {err}", "staged upload")
                    rec["transport"]["bytes_moved"] = rec["transport"].get("bytes_moved", 0) + extra_src.stat().st_size
                    _note_upload(extra_dest)
                shipped.append(extra_dest)
        if _batch is not None:
            # The batched post read settles the deferred
            # verifies before the seed/branch windows spend
            # the channel, on the standing verify error.
            err = _batch.finish(heartbeat=_beat)
            if err is not None:
                return _fail_prelaunch(rec, err, "batched verify")
        if seed_ctx is not None:
            # The seed's uploads: launch.upload_seed_files
            # lands them in the run's directory, and the apply
            # below writes the run's own seed dest under the
            # same directory. A seed whose uploads did not
            # land is a failed run, never a job launched
            # against a missing tree.
            err = upload_seed_files(session, seed_ctx, run_id, heartbeat=_beat)
            if err is not None:
                return _fail_prelaunch(rec, err, "seed uploads")
            _note_upload(seed_ctx["bundle_path"].name)
            # The seed window's manifest (launch.upload_seed_files):
            # the bundle, its manifest, the apply script, and
            # the argv module the apply loads.
            shipped += [seed_ctx["bundle_path"].name, seed_ctx["bundle_path"].name + ".manifest.json", "apply_bundle_remote.py", "argv.py"]
        if branch_ctx is not None:
            # Branch transport: drive the base clone to the declared
            # tip before any launch (launch.drive_branch_window).
            err = drive_branch_window(session, rec, transport, branch_ctx, run_id, heartbeat=_beat)
            if err is not None:
                return _fail_prelaunch(rec, err, "branch window")
            _note_upload("base_clone.sh")
        seeded = False
        if seed_ctx is not None:
            # Seed the run's own dest on the VM from the run's
            # own bundle copy and verify the manifest's tree in
            # the seed's own output before any launch. The dest
            # stands under the run's upload directory
            # (runs/<run_id>/<dest>), never the shared
            # per-registry dest: two seeded launches used to
            # write one dest, which is what held the seed apply
            # inside the stripped launch lock. The record's
            # bundle_seed stamp keeps naming the registry dest
            # the run's copy serves.
            _ident = seed_ctx.get("git_identity")
            _ident_args = (
                f",'--user-name',{_ident['name']!r},'--user-email',{_ident['email']!r}"
                if _ident
                else ""
            )
            seed_remote = REPO / "var" / f"seed-{run_id}.py"
            seed_remote.write_text(
                "import subprocess\n"
                f"r = subprocess.run(['python3','{run_upload_dir(run_id)}/apply_bundle_remote.py','{run_upload_dir(run_id)}/{seed_ctx['bundle_path'].name}','{run_upload_dir(run_id)}/{seed_ctx['dest']}','--origin-url','{seed_ctx['clone_url']}'{_ident_args}], capture_output=True, text=True)\n"
                "print(r.stdout); print(r.stderr[-500:])\n"
            )
            _beat()
            try:
                sr = colab("exec", "-s", session, "--timeout", "1800", "-f", str(seed_remote), timeout=1900)
                seed_out = sr.stdout
            except subprocess.TimeoutExpired:
                # A seed timeout is a failed seed (the verify
                # below cannot pass on no output), never a dead
                # launcher stranding the record at "starting".
                seed_out = ""
                lease.append_launch_outcome(REPO, session, "seed", False, "seed exec timed out")
            if '"applied": true' not in seed_out or seed_ctx["manifest"]["tree"] not in seed_out:
                return _fail_prelaunch(rec, f"bundle seed: seed did not verify: {seed_out.strip()[-300:]}", "bundle seed verify")
            lease.append_launch_outcome(REPO, session, "seed", True, seed_ctx["dest"])
            # The plant's readback verdict rides the apply's
            # JSON; record it beside the intended pair so the
            # record distinguishes planted from merely meant.
            for _line in reversed(seed_out.splitlines()):
                try:
                    _apply = json.loads(_line)
                except (ValueError, json.JSONDecodeError):
                    continue
                if isinstance(_apply, dict) and "applied" in _apply:
                    rec["bundle_seed"]["git_identity_result"] = _apply.get("git_identity")
                    _beat.witness_save()
                    break
            seeded = True
        # Relative to the session working dir (/content on a real Colab VM;
        # the fake CLI's sandbox root under test) so the same code runs both.
        # Per-run: a fixed dir leaks the previous run's heartbeat tail,
        # checkpoint, and outputs into this run's completion check.
        remote_out = f"{job_name}-out-{run_id}"
        # The record carries the job's own bounds from here:
        # its timeout (the classifier's and the actuator's
        # timeout legs read the record, and a record without
        # one left both blind) and its heartbeat declaration
        # (the actuator's pre-kill life check reads it). The
        # uploads stamp lands in the same save: the basenames
        # the window shipped, from its own accounting above.
        rec["uploads"] = shipped
        # The declared outputs ride the same stamp — dispatch
        # normalized them to plain local names at load (pull's
        # string contract), so the record carries the names
        # themselves: the actuator's pre-kill declared-output
        # stat reads the record beside the heartbeat, never
        # the manifest.
        rec["outputs"] = [
            name for name in job.get("outputs") or [] if isinstance(name, str)
        ]
        rec.update(state="running", remote_out=remote_out, launch_session=session, extra_args=extra_args, launch_phase="launching", timeout_s=timeout_s_of(job), heartbeat=heartbeat_of(job), heartbeat_max_age_s=heartbeat_max_age_of(job))
        save_collector_evidence(rec, rec.get("caller"))
        _daemon_log_line(rec, f"phase launching on {session}")
        # Detached launch (default pending the kill-matrix verdict): a short
        # exec starts the job under nohup; the CLI is never the job's lifeline.
        # The payload runs under a stamp wrapper (launch.build_launch_stamp):
        # its exit code lands at <remote_out>.exit-code, so a payload that
        # never writes a checkpoint still reports its outcome truthfully
        # (checkpoint-less gate jobs recorded failed on green
        # runs), and the wrapper reaps the run's leaked processes at job
        # end before the stamp lands. Manifest args naming an upload point
        # at the run's own copy (launch.rewrite_upload_args, Step 5); the
        # extra args after -- are the operator's own argv and pass verbatim.
        job_args = "".join(f",'{a}'" for a in rewrite_upload_args(job.get("args", []), {Path(u).name for u in job.get("uploads", [])}, run_id) + (["--skip-clone"] if seeded else []) + extra_args)
        stamp = build_launch_stamp(remote_script, remote_out, job_args, run_id, results=(rec.get("results") or {}).get("push_spec"))
        # The share's env half (venue-state mechanism, step 4):
        # the local launch stamps GATE_WORKERS into the run
        # environment from the record's share when the
        # venue-state surface sized it; the Colab spawn carries
        # the same value in its environment — the stamp
        # wrapper inherits the spawn's env, and the payload's
        # own spawn inherits the wrapper's — so a job reading
        # the env sees the share the record carries, on either
        # venue. A share the surface did not size (any other
        # basis, or no workers) stamps nothing, the local
        # form's discipline; without it the launch string is
        # the form it has always been.
        _share = rec.get("share") or {}
        _gate_workers = _share.get("workers") if _share.get("basis") == "state" else None
        _env_setup = ""
        _env_arg = ""
        if _gate_workers:
            _env_setup = f"import os; _env = dict(os.environ); _env['GATE_WORKERS'] = {str(_gate_workers)!r}; "
            _env_arg = ", env=_env"
        # The spawn's pid is the job tree's root on the
        # session (nohup execs the stamp wrapper under the
        # same pid, in its own session): the launcher prints
        # it as root_pid= for the record stamp below
        # (venue-state plan, step 2). A handle with no pid
        # to print — the fake venue's synchronous Popen —
        # prints an empty value and stamps nothing.
        launch = (
            f"import subprocess; {_env_setup}_root = subprocess.Popen(['nohup','python3','-c',{stamp!r}],"
            f" stdout=open('{remote_out}.log','w'), stderr=subprocess.STDOUT, start_new_session=True{_env_arg}); "
            f"print('root_pid=' + str(getattr(_root, 'pid', '') or ''))"
        )
        launcher = REPO / "var" / f"launch-{run_id}.py"
        launcher.parent.mkdir(parents=True, exist_ok=True)
        launcher.write_text(launch + "\nprint('launched')\n")
        rec["launch_at"] = now()
        _beat.witness_save()
        # The launch exec's outcome is CHECKED, and the launch is
        # then confirmed against the venue before the record may
        # claim polling. Until this existed the exec's result was
        # ignored entirely — and its timeout re-raised through
        # the launcher — so a launch that never landed (the
        # daemon's exec lost under kernel saturation) left a
        # record claiming a run that did not exist, forever
        # (the consol records). The stamp wrapper opens
        # the job's log at spawn, so a landed launch has a
        # footprint (pids, log, checkpoint, or exit stamp) on
        # the first reader pass; total absence is a lost launch.
        reader = write_reader(run_id, remote_out, job.get("outputs", []))
        # The confirmation is a reader pass and shares the poll
        # timeout's discipline (a test that shrinks poll timeouts
        # shrinks this one too), capped at 120 s so a wedged
        # channel cannot hold the launcher for a full poll bound.
        confirm_timeout = int(os.environ.get("VENUE_RUN_CONFIRM_TIMEOUT_S") or min(int(os.environ.get("VENUE_RUN_POLL_TIMEOUT_S", "300")), 120))

        def _footprint_of(state) -> bool:
            return bool(state) and bool(state.get("job_pids") or state.get("exit_stamp") is not None or state.get("job_log_tail") or state.get("checkpoint"))

        # A launch-exec TIMEOUT is not a failed launch: the
        # exec rides the same stalling channel as the uploads
        # (the upload wedge reached it solo — two resumes
        # died on "launch exec timed out" inside one stall
        # episode while the instance answered a probe exec in
        # seconds), and a timed-out bootstrap may already have
        # spawned the job, so re-firing blindly would spawn a
        # duplicate. The timeout discipline is the window's
        # wall-budget form (upload_window) carried to the
        # launch exec: read the footprint on a fresh call —
        # present, the launch confirms on that reading and no
        # second exec fires; absent, the bootstrap re-fires
        # ONCE inside the launch wall budget; still absent
        # after the re-fire's own timeout, the launch fails
        # with the named channel-stall error. The budget
        # (VENUE_RUN_LAUNCH_BUDGET_S, default 900) prices the
        # whole sequence: two execs at their 300 s bound plus
        # two confirmation reads at their 120 s cap.
        launch_error = None
        launch_timeout = int(os.environ.get("VENUE_RUN_LAUNCH_TIMEOUT_S", "300"))
        launch_budget_s = float(os.environ.get("VENUE_RUN_LAUNCH_BUDGET_S", "900"))
        launch_started = time.monotonic()
        lr = None
        cstate = None
        _confirm_error = None
        fires = 0
        stall_failed = False
        while True:
            fires += 1
            fire_timed_out = False
            launch_error = None  # each fire's outcome stands on its own
            _beat()
            try:
                lr = colab("exec", "-s", session, "--timeout", "120", "-f", str(launcher), timeout=launch_timeout)
                if lr.returncode != 0 or "launched" not in lr.stdout:
                    launch_error = f"launch exec rc {lr.returncode}: {(lr.stderr or lr.stdout).strip()[-200:]}"
            except subprocess.TimeoutExpired:
                fire_timed_out = True
                launch_error = "launch exec timed out"
            if not fire_timed_out:
                break
            cstate, _confirm_error = read_reader(session, reader, confirm_timeout)
            if _footprint_of(cstate):
                # The timed-out exec landed: the launch
                # confirms on this very reading, and no
                # second bootstrap ever fires.
                launch_error = None
                break
            if fires >= 2 or time.monotonic() - launch_started > launch_budget_s:
                stall_failed = True
                break
            # Absent, with budget for the one re-fire: the
            # reading just taken is spent — the re-fired
            # launch earns a fresh confirmation below.
            cstate = None
            _confirm_error = None
        if stall_failed:
            elapsed = time.monotonic() - launch_started
            stall_error = (f"channel stall: launch exec for {run_id} timed out on {fires} fire(s) across "
                           f"{elapsed:.0f}s with no job footprint on {session} (phase: launch exec) — the "
                           f"session's exec channel is stalling; the launch failed fast instead of stacking retries")
            lease.append_launch_outcome(REPO, session, "launch", False, "launch exec channel stall")
            mark_terminal(rec, "failed", error=stall_error)
            stamp_consumption(
                rec,
                f"closed by venue-runner: channel-stall failure delivered to the launching "
                f"caller ({rec.get('caller')}) at the foreground poll — the launch exec "
                "timed out with no job footprint; no payload ran",
                collector=rec.get("caller"))
            print(json.dumps({"run_id": run_id, "state": "failed", "error": stall_error}, indent=2))
            return 1
        if launch_error is None and lr is not None:
            # The root_pid the launcher printed (above) rides
            # the record from here: every save below carries
            # it. An exec that failed or timed out read no
            # pid back, and an empty printed value stamps
            # nothing — root_pid is present only when read.
            for _line in lr.stdout.splitlines():
                _line = _line.strip()
                if _line.startswith("root_pid="):
                    try:
                        rec["root_pid"] = int(_line.partition("=")[2])
                    except ValueError:
                        pass
                    break
        lease.append_launch_outcome(REPO, session, "launch", launch_error is None, launch_error or run_id)
        if cstate is None:
            cstate, _confirm_error = read_reader(session, reader, confirm_timeout)
        footprint = _footprint_of(cstate)
        if footprint:
            rec["state"] = "polling"
            rec["launch_phase"] = "launched"
            rec["launch_confirmed_at"] = now()
            _daemon_log_line(rec, "launch confirmed")
            rec["last_evidence_at"] = rec["launch_confirmed_at"]
            stamp_collector(rec, rec.get("caller"))
            # A confirmed launch is this attempt's truth: a
            # prior attempt's launch_lost / error (a resume
            # carries both on the record) die in this same
            # save — a record must never read confirmed and
            # lost at once (the record-truth item).
            rec.pop("launch_lost", None)
            rec.pop("error", None)
            # The machine that actually runs the job, from
            # the confirmation reader's own probe (cgroup-
            # aware): sizing reads the measured shape, not
            # the lease's declared one.
            machine = cstate.get("machine")
            if isinstance(machine, dict):
                rec["measured_shape"] = {**machine, "at": rec["launch_confirmed_at"]}
            save_collector_evidence(rec, rec.get("caller"))
        elif cstate is not None:
            # The channel answered and there is no footprint:
            # the launch is lost, and the record closes honestly
            # now instead of claiming a run that does not exist.
            mark_terminal(rec, "failed", launch_lost=True, error=f"launch never landed on {session} ({launch_error or 'no job footprint on the confirmation read'}); relaunch with --resume {run_id} to retry")
            stamp_consumption(
                rec,
                f"closed by venue-runner: launch-lost failure delivered to the launching "
                f"caller ({rec.get('caller')}) at the foreground poll — no job footprint "
                "on the confirmation read; the launch never landed",
                collector=rec.get("caller"))
            print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
            return 1
        elif launch_error is None:
            # The venue accepted the launch (the exec printed
            # 'launched') but the confirmation read produced no
            # evidence — the refusing channel is the unknown, and
            # an accepted launch reads polling as it always has,
            # stamped unconfirmed with the failed read noted as
            # poll evidence. Reconciles confirm it, or close it
            # past the absence grace if nothing ever lands.
            rec["state"] = "polling"
            rec["launch_unconfirmed_at"] = now()
            rec["last_poll_error"] = _confirm_error
            stamp_collector(rec, rec.get("caller"))
            save_collector_evidence(rec, rec.get("caller"))
        else:
            # The launch exec itself failed AND the confirmation
            # read is unreadable: nothing is known, and the
            # record stays in the pre-polling "running" state,
            # stamped unconfirmed — polls reconcile it if the
            # job exists, and the sweep's stale-running rule
            # closes it if nothing ever confirms.
            rec["launch_unconfirmed_at"] = now()
            rec["last_poll_error"] = _confirm_error
            stamp_collector(rec, rec.get("caller"))
            save_collector_evidence(rec, rec.get("caller"))
        # The claim→launch span (branch transport plan; launch.stamp_transport_span).
        stamp_transport_span(rec)
        save_collector_evidence(rec, rec.get("caller"))
        if detach_flag:
            # E5: launch exactly as the foreground form, write
            # the record, return. usage_before is stamped now —
            # the reconcile that finalizes this run reads it from
            # the record, not from a dead process's locals. The
            # finally below skips the close-out for a detached
            # launch: no finish_job (the registration is the
            # run's liveness evidence), no stop, no capture.
            detached = True
            rec["detached_launch"] = True
            rec["usage_before"] = usage_before
            save_collector_evidence(rec, rec.get("caller"))
            # The launch result prints BEFORE any advisory
            # pass runs (commission supplement:
            # the overlap crash's worst property was eating the
            # run_id — a lane that loses its launcher before the
            # print cannot even name the run it must adopt).
            # Warnings follow on the record and stderr only —
            # the launch object stays the sole stdout object,
            # exactly as before the check existed, so a consumer
            # parsing stdout whole is untouched.
            print(json.dumps({"run_id": run_id, "session": session, "state": rec["state"]}, indent=2), flush=True)
            name_warnings(rec, session, run_id, job.get("outputs", []))
            return 0
        name_warnings(rec, session, run_id, job.get("outputs", []))
        deadline = time.time() + timeout_s_of(job)
        cadence = job.get("checkpoint_pull_seconds", 300)
        # A checkpoint poll that outlives its subprocess timeout
        # is a failed poll, not a dead poller (an
        # uncaught TimeoutExpired killed the poller mid-run and
        # stranded the record at polling while the payload
        # completed). The timeout is env-tunable for the same
        # reason the cadence is a manifest value: tests shrink it.
        poll_timeout = int(os.environ.get("VENUE_RUN_POLL_TIMEOUT_S", "300"))
        state = {}
        while time.time() < deadline:
            time.sleep(cadence)
            # A failed poll — subprocess timeout or unreadable
            # answer — is counted, not fatal (an
            # uncaught TimeoutExpired killed the poller and
            # stranded the record at polling while the payload
            # completed); E11 bounds the count and classifies it.
            state, poll_error = read_reader(session, reader, poll_timeout)
            if state is None:
                if register_poll_failure(rec, session, poll_error, collector=rec.get("caller")) == "failed":
                    stamp_consumption(
                        rec,
                        f"closed by venue-runner: failed verdict (poll-failure bound "
                        f"reached) delivered to the launching caller ({rec.get('caller')}) "
                        "at the foreground poll",
                        collector=rec.get("caller"))
                    print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
                    return 1
                continue
            done_units = (state.get("checkpoint") or {}).get("completed_units", 0)
            rec["last_checkpoint_units"] = done_units
            rec["last_evidence_at"] = now()
            stamp_collector(rec, rec.get("caller"))
            rec["poll_failures"] = 0
            save_collector_evidence(rec, rec.get("caller"))
            if job.get("outputs") and results_route(rec) != "branch":
                pull_outputs(rec, job, session, remote_out, state)
                save_collector_evidence(rec, rec.get("caller"))
            log = state.get("heartbeat_tail") or []
            # The checkpoint exit_code leg mirrors --poll's: a
            # payload whose checkpoint is its last act while its
            # process lingers has already decided its outcome,
            # and finalize reads that code as authoritative.
            if any("complete" in ln for ln in log) or (job.get("units") and done_units >= job["units"]) or state.get("exit_stamp") is not None or (state.get("checkpoint") or {}).get("exit_code") is not None:
                break
            if not state.get("job_pids") and not state.get("job_log_tail") and state.get("exit_stamp") is None and not state.get("checkpoint") and _launch_age_s(rec) > _absence_grace_s():
                # Total absence past the grace bound: no process,
                # no log, no checkpoint, no stamp — the launch
                # never landed (the confirmation read's one pass
                # can race a slow kernel; a grace of polls cannot).
                mark_terminal(rec, "failed", launch_lost=True, error=f"no job footprint on {session} {_absence_grace_s()}s after launch: the launch never landed; relaunch with --resume {run_id} to retry")
                stamp_consumption(
                    rec,
                    f"closed by venue-runner: launch-lost failure delivered to the launching "
                    f"caller ({rec.get('caller')}) at the foreground poll — no job footprint "
                    f"on {session} past the absence grace; the launch never landed",
                    collector=rec.get("caller"))
                print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
                return 1
            if not state.get("job_pids") and state.get("job_log_tail"):
                # The launched process is gone and its launcher log
                # is all that exists: the job died before producing
                # a checkpoint — shell_job refusing a never-uploaded
                # --script file is the proven case (its
                # one-line refusal sat in this log while the poller
                # polled an empty out dir through two timeouts,
                # ~40 min of apparent progress). A completed job
                # always trips the completion check above in the
                # same poll, so reaching here means death, not
                # completion: fail with the log tail in hand.
                tail = "\n".join(state["job_log_tail"])
                mark_terminal(rec, "failed", error=(f"job exited before completing; remote log tail: {tail}")[-500:])
                stamp_consumption(
                    rec,
                    f"closed by venue-runner: exited-early failure delivered to the launching "
                    f"caller ({rec.get('caller')}) at the foreground poll — the launched "
                    "process is gone with no completion signal; the remote log tail is on "
                    "the record",
                    collector=rec.get("caller"))
                print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
                return 1
        stamp_collector(rec, rec.get("caller"))
        rc, result = finalize_run(rec, job, session, remote_out, state, usage_before)
        if result.get("state") == "collecting":
            # The payload is done; only the output transfer
            # failed. The finally below tears the session down
            # when this call returns, so the retries live here,
            # on the poll cadence inside a bounded hold: each
            # pass re-reads the session and finalize retries
            # the pull. On expiry one last finalize closes
            # without the hold and names the collection failure
            # on the record — closing is honest there because
            # the teardown ends collection either way.
            hold_deadline = time.time() + int(os.environ.get("VENUE_RUN_COLLECTION_HOLD_S", "900"))
            while result.get("state") == "collecting" and time.time() < hold_deadline:
                time.sleep(cadence)
                state2, _hold_error = read_reader(session, reader, poll_timeout)
                if state2 is not None:
                    state = state2
                stamp_collector(rec, rec.get("caller"))
                rc, result = finalize_run(rec, job, session, remote_out, state, usage_before)
            if result.get("state") == "collecting":
                rc, result = finalize_run(rec, job, session, remote_out, state, usage_before, hold=False)
        if result.get("state") != "collecting":
            # finalize_run terminalized the record and its
            # result returns to the launching caller here —
            # the delivery is the consumption, payload
            # exit 1 included.
            stamp_consumption(
                rec,
                f"closed by venue-runner: {result.get('state') or rec.get('state')} verdict "
                f"from finalize delivered to the launching caller ({rec.get('caller')}) "
                "at the foreground poll",
                collector=rec.get("caller"))
            # The settle-time retirement (the transport
            # cure): a branch-route run consumed at this
            # delivery retires its branch in the same act
            # when no unconsumed run stands on it. Best-
            # effort around the delivery — a failure is a
            # finding on the result, never a broken close.
            try:
                from .results_lifecycle import retire_branch_at_settle

                retirement = retire_branch_at_settle(rec)
            except Exception as exc:  # noqa: BLE001 — the delivery stands; the cadence pass is the backstop
                retirement = {"action": "retire-failed", "error": f"{type(exc).__name__}: {exc}"}
            if retirement is not None:
                result["results_retirement"] = retirement
        print(json.dumps(result, indent=2))
        return rc
    finally:
        # Staged byte streams whose upload never landed (a
        # failed window) do not stand either: the staging is
        # transient by the sealed form's discipline.
        for staged_path in staged_paths:
            staged_path.unlink(missing_ok=True)
        # A detached launch returns with the job still running:
        # no finish_job (the registration is the run's liveness
        # evidence until a reconcile closes it out), no stop, no
        # capture — the reconcile owns the close-out.
        if not detached:
            if use_lease:
                lease.finish_job(REPO, run_id)
            else:
                colab("stop", "-s", session, timeout=120)
            mirror("capture")
