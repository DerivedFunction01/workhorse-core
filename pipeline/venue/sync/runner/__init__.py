#!/usr/bin/env python3
"""The job runner: sync in, execute detached, poll, pull results.

bin/venue-run is the thin entry point; its body lives in this
package, split by seam (consolidation Wave 2, Lane B5 — the code
moved verbatim, no behaviour change):

- foundation: repo roots, the CLI funnel binding, the lease /
  registry / transfer module handles, now(), mirror().
- records: run-record persistence and the terminal-event outbox
  (save/load, mark_terminal).
- birth: the birth face's verdict — a starting record whose
  claiming launcher is provably dead on its birth stamps
  settles launch-lost (launch_lost, settle_launch_losts).
- reader: the per-run reader payload and the poll-failure
  classification (write_reader, read_reader, register_poll_failure).
- pull: output pulls and the terminal finalize (pull_outputs,
  finalize_run).
- sweep: the orphan / stale-record reconcile (orphan_sweep).
- replace: re-placement of a run whose recorded session
  binding is proven absent (acquire_session).
- launch: verified pre-launch uploads and the acquire-refusal
  orphan notes (upload_one, orphan_notes).
- verbs: the non-launch verbs (poll_run, wait_run) and the
  poller's lease close-out.
- dispatch: the launch front end — flag and claim
  resolution, manifest and shape settlement, the run-record
  claim, seed / transport setup, and lease acquire.
- execute: the launch window — uploads, the seed and branch
  windows, the confirmed detached launch, the foreground
  poll loop, and finalize under the close-out finally.
- main: argument parsing and verb routing.

The package re-exports the former bin/venue-run module's whole
surface under its existing names: consumers load bin/venue-run
by path (as "venue_run") and address colab / load_run_record /
TERMINAL_STATES / main on it, and the thin entry binds these
names from here.
"""

from . import foundation
from . import dispatch, execute, launch, pull, reader, records, replace, sweep, verbs

from .foundation import REPO, RUNS, cli, colab, colab_bin, colab_env, TOKEN, lease, mirror, now, repo_registry, transfer
from .birth import launch_lost, settle_launch_lost, settle_launch_losts
from .claims import JobDiverged, JobUnsealed, ManifestUnreadable, load_manifest
from .manifest_shape import preflight_error
from .outcome import classify_outcome
from .records import TERMINAL_STATES, VENUE_FRAGILITY, claim_first_save, correct_terminal, emit_terminal_event, failure_history, is_shard, is_shard_parent, job_family, live_share_census, live_share_workers, load_run_record, mark_terminal, newest_record_for_job, outbox_path, save_record, shard_set_state, shard_stamp_from_env, stamp_consumption, stamp_evidence, stamp_parent, stamp_terminal_consumption_evidence, store_failure_history, venue_fragility
from .reader import LAUNCH_ABSENCE_GRACE_S, POLL_FAILURE_BOUND, _absence_grace_s, _launch_age_s, read_reader, register_poll_failure, write_reader
from .pull import SINGLE_FILE_CEILING_BYTES, finalize_run, pull_outputs
from .sweep import STALE_RUNNING_S, STALE_STARTING_S, finalize_local_record, orphan_sweep, settle_stale_collection_holds, terminal_stale_never_evidenced
from .replace import acquire_session
from .launch import UPLOAD_CHUNK_THRESHOLD_BYTES, orphan_notes, upload_one
from .verbs import close_out_lease, poll_run, wait_run
from .main import main

__all__ = [
    "REPO", "RUNS", "cli", "lease", "repo_registry", "transfer",
    "colab", "colab_bin", "colab_env", "TOKEN",
    "mirror", "now",
    "TERMINAL_STATES", "save_record", "claim_first_save", "live_share_census", "live_share_workers", "load_run_record", "newest_record_for_job",
    "outbox_path", "emit_terminal_event", "mark_terminal", "correct_terminal", "stamp_consumption", "stamp_evidence", "stamp_terminal_consumption_evidence",
    "shard_stamp_from_env", "is_shard", "is_shard_parent", "stamp_parent",
    "shard_set_state", "VENUE_FRAGILITY", "venue_fragility",
    "failure_history", "store_failure_history", "job_family",
    "launch_lost", "settle_launch_lost", "settle_launch_losts",
    "ManifestUnreadable", "JobDiverged", "JobUnsealed", "load_manifest", "preflight_error", "classify_outcome",
    "POLL_FAILURE_BOUND", "LAUNCH_ABSENCE_GRACE_S",
    "_absence_grace_s", "_launch_age_s",
    "write_reader", "read_reader", "register_poll_failure",
    "SINGLE_FILE_CEILING_BYTES", "pull_outputs", "finalize_run",
    "STALE_RUNNING_S", "STALE_STARTING_S", "orphan_sweep", "finalize_local_record", "settle_stale_collection_holds", "terminal_stale_never_evidenced",
    "acquire_session",
    "UPLOAD_CHUNK_THRESHOLD_BYTES", "upload_one", "orphan_notes",
    "close_out_lease", "poll_run", "wait_run", "main",
]
