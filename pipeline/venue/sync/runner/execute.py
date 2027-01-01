#!/usr/bin/env python3
"""The launch window: session creation on the lease-disabled
fallback, the run's uploads, the seed and branch windows,
the confirmed detached launch, the foreground poll loop and
finalize — under the close-out finally (lease finish /
"""

import json
import subprocess
import sys
from pathlib import Path

from .beat import LaunchBeat
from .execute_launch import LauncherExec, drive_launch
from .execute_poll import poll_and_finalize
from .foundation import REPO, colab, env, lease, mirror, now
from .launch import UPLOAD_CHUNK_THRESHOLD_BYTES, build_launch_stamp, drive_branch_window, ensure_run_dir, rewrite_upload_args, run_upload_dir, stamp_transport_span, upload_one, upload_seed_files
from .manifest_shape import heartbeat_max_age_of, heartbeat_of, manifest_entry_path, timeout_s_of
from .payload_clone import drive_payload_leg, parse_payload_sources, payload_leg_face, transfer_leg_face
from .records import mark_terminal, save_collector_evidence, save_record, stamp_consumption
from .warnings import name_warnings

# The bundle seed's apply rides the checked-in
# parameterized runner (remote/seed_apply.py,
# venue-refresh Step 12 remainder): the run's
SEED_APPLY_RUNNER = REPO / "sync" / "runner" / "remote" / "seed_apply.py"


def close_launch_failure(rec: dict, error: str, leg: str) -> None:
    """A launch failure's terminal close, shared by the
    launch window's pre-launch legs (through _fail_prelaunch
    below) and the dispatch front end's own failure legs
    """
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
    """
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
            """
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
        remote_script = f"{run_upload_dir(run_id)}/{script.name}"
        # Launch-phase stamps: the window from the
        # record's creation to the state=running save below is
        # minutes of CLI round trips on a loaded session
        rec["launch_phase"] = "uploading"
        _beat.witness_save()
        _daemon_log_line(rec, "phase uploading")

        def _note_upload(name: str) -> None:
            """The window's per-file progress stamp: each
            landed file advances the record's upload_progress
            (the file, the cumulative bytes_moved, the stamp)
            """
            rec["upload_progress"] = {"file": name, "bytes_moved": rec["transport"].get("bytes_moved", 0), "at": now()}
            _beat.witness_save()
            _daemon_log_line(rec, f"uploaded {name} ({rec['transport'].get('bytes_moved', 0)} B cumulative)")
        # A resumed run's window re-entry (window_resume):
        # a leg the prior attempt already verified in the
        # run's own directory is skipped, not replayed, so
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
        shipped: list[str] = []
        # The run's remote upload directory first (Step 5):
        # every pre-launch upload below lands inside it, and
        # an upload into a directory that does not exist fails
        err = ensure_run_dir(session, run_id, heartbeat=_beat)
        if err is not None:
            return _fail_prelaunch(rec, err, "run dir")
        # Uploads land in the run's own directory (Step 5),
        # so a concurrent launch's uploads cannot meet them.
        # Nothing in this launch window serializes against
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
        sealed_upload_bytes = ctx.get("sealed_upload_bytes") or {}
        # The payload declaration's legs (payload_clone's
        # form): a declared leg rides its session-side
        # clone/pull into the same slot the transfer would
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
            _ident = seed_ctx.get("git_identity")
            seed_env = [
                "--env", f"VENUE_RUN_DIR={run_upload_dir(run_id)}",
                "--env", f"VENUE_BUNDLE_NAME={seed_ctx['bundle_path'].name}",
                "--env", f"VENUE_DEST={seed_ctx['dest']}",
                "--env", f"VENUE_ORIGIN_URL={seed_ctx['clone_url']}",
            ]
            if _ident:
                seed_env += [
                    "--env", f"VENUE_USER_NAME={_ident['name']}",
                    "--env", f"VENUE_USER_EMAIL={_ident['email']}",
                ]
            _beat()
            try:
                sr = colab("exec", "-s", session, "--timeout", "1800", *seed_env, "-f", str(SEED_APPLY_RUNNER), timeout=1900)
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
        remote_out = f"{job_name}-out-{run_id}"
        # The record carries the job's own bounds from here:
        # its timeout (the classifier's and the actuator's
        # timeout legs read the record, and a record without
        rec["uploads"] = shipped
        # The declared outputs ride the same stamp — dispatch
        # normalized them to plain local names at load (pull's
        # string contract), so the record carries the names
        rec["outputs"] = [
            name for name in job.get("outputs") or [] if isinstance(name, str)
        ]
        rec.update(state="running", remote_out=remote_out, launch_session=session, extra_args=extra_args, launch_phase="launching", timeout_s=timeout_s_of(job), heartbeat=heartbeat_of(job), heartbeat_max_age_s=heartbeat_max_age_of(job))
        save_collector_evidence(rec, rec.get("caller"))
        _daemon_log_line(rec, f"phase launching on {session}")
        # Detached launch (default pending the kill-matrix verdict): a short
        # exec starts the job under nohup; the CLI is never the job's lifeline.
        # The payload runs under a stamp wrapper (launch.build_launch_stamp):
        job_args = "".join(f",'{a}'" for a in rewrite_upload_args(job.get("args", []), {Path(u).name for u in job.get("uploads", [])}, run_id) + (["--skip-clone"] if seeded else []) + extra_args)
        # Bucket rendezvous (adapter doc, Form B): a
        # bucket-declared run plants its grant and carries
        # the rendezvous in its stamp - the snippet source
        # read from its one tracked home, its env on the
        # launcher - and a refused or absent adapter
        # degrades the run to the pull route on its record
        # rather than failing it.
        _rendezvous_spec = None
        _rendezvous_env: tuple = ()
        _results_face = rec.get("results") or {}
        if _results_face.get("route") == "bucket":
            from . import bucket as _bucket_mod
            from .records import stamp_route_degradation as _stamp_deg

            _backend = _bucket_mod.load_backend()
            if _backend is None:
                _stamp_deg(rec, route="bucket", reason="adapter-absent", fallback_route="pull")
                save_record(rec)
            else:
                try:
                    from datetime import datetime as _dt, timedelta as _td, timezone as _tz

                    _expires = (_dt.now(_tz.utc) + _td(seconds=timeout_s_of(job) + 3600)).isoformat()
                    _backend.grant_session(session, _results_face.get("prefix"), _expires)
                    _snippet = (REPO / "adapters" / "colab" / "snippets" / "jobs" / "bucket_rendezvous.py").read_text()
                    _rendezvous_spec = {"run_id": run_id, "source": _snippet}
                    _token = env.get("HF_TOKEN") or env.get("HUGGINGFACE_HUB_TOKEN") or ""
                    _rendezvous_env = tuple(
                        _bucket_mod.rendezvous_env(rec, _backend, _token).items())
                except _bucket_mod.BucketUnavailable as _exc:
                    _stamp_deg(rec, route="bucket", reason=_exc.reason, fallback_route="pull", reset_s=_exc.reset_s)
                    save_record(rec)
        stamp = build_launch_stamp(remote_script, remote_out, job_args, run_id, results=(rec.get("results") or {}).get("push_spec"), rendezvous=_rendezvous_spec)
        # The share's env half (venue-state mechanism, step 4):
        # the local launch stamps GATE_WORKERS into the run
        # environment from the record's share when the
        _share = rec.get("share") or {}
        _gate_workers = _share.get("workers") if _share.get("basis") == "state" else None
        # The spawn's pid is the job tree's root on the
        # session (nohup execs the stamp wrapper under the
        # same pid, in its own session): the launcher prints
        launcher = LauncherExec(stamp, str(_gate_workers) if _gate_workers else None, _rendezvous_env)
        rec["launch_at"] = now()
        _beat.witness_save()
        launch_exit, reader = drive_launch(rec, job, session, run_id, remote_out, launcher, _beat, lambda note: _daemon_log_line(rec, note))
        if launch_exit is not None:
            return launch_exit
        # The claim→launch span (branch transport plan; launch.stamp_transport_span).
        stamp_transport_span(rec)
        save_collector_evidence(rec, rec.get("caller"))
        if detach_flag:
            # E5: launch exactly as the foreground form, write
            # the record, return. usage_before is stamped now —
            # the reconcile that finalizes this run reads it from
            detached = True
            rec["detached_launch"] = True
            rec["usage_before"] = usage_before
            save_collector_evidence(rec, rec.get("caller"))
            # The launch result prints BEFORE any advisory
            # pass runs (commission supplement:
            # the overlap crash's worst property was eating the
            print(json.dumps({"run_id": run_id, "session": session, "state": rec["state"]}, indent=2), flush=True)
            name_warnings(rec, session, run_id, job.get("outputs", []))
            return 0
        name_warnings(rec, session, run_id, job.get("outputs", []))
        return poll_and_finalize(rec, job, session, run_id, remote_out, reader, usage_before)
    finally:
        # Staged byte streams whose upload never landed (a
        # failed window) do not stand either: the staging is
        # transient by the sealed form's discipline.
        for staged_path in staged_paths:
            staged_path.unlink(missing_ok=True)
        # A detached launch returns with the job still running:
        # no finish_job (the registration is the run's liveness
        # evidence until a reconcile closes it out), no stop, no
        if not detached:
            if use_lease:
                lease.finish_job(REPO, run_id)
            else:
                colab("stop", "-s", session, timeout=120)
            mirror("capture")
