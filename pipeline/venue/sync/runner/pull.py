#!/usr/bin/env python3
"""The pull path: declared-output downloads at every checkpoint
cadence and once more as the authoritative final pull, plus the
terminal finalize the foreground poll loop and --poll share.
"""

import hashlib
import json
import subprocess
import time
from datetime import datetime, timezone

from .foundation import JOBS, REPO, colab, epoch, now, transfer
from .records import _pass_records, is_terminal_face, mark_terminal, register_terminal_hook, save_collector_evidence, save_record
from .results_form import results_route


def _stamp_pull_error(rec: dict, name: str, msg: str) -> None:
    """One failed pull attempt, recorded twice over: the
    human-readable last_pull_error the record has always
    carried, and the per-name pull_failures map finalize
    """
    rec["last_pull_error"] = msg
    rec.setdefault("pull_failures", {})[name] = msg

# E6: the file channel's measured single-file reliability ceiling
# (AGENTS.md, file channel) — a declared output larger than this
# moves by the chunked route, never as one download.
SINGLE_FILE_CEILING_BYTES = 50 * 1024 * 1024


def pull_outputs(rec: dict, job: dict, session: str, remote_out: str, reader_state: dict | None = None) -> list:
    """Download the declared outputs to results/<run_id>/.
    Runs at every checkpoint cadence while the job runs — the
    manifest's checkpoint_pull_seconds is a pull cadence, not
    """
    if results_route(rec) == "bucket":
        # Pull is retired for bucket-declared Colab runs
        # (venue-refresh Step 5): the route refuses the
        # pull leg — the run settles from its bucket
        # marker, never from a download.
        return rec.get("pulled", [])
    pulled_now = []
    stats = (reader_state or {}).get("outputs") or {}
    stored = rec.setdefault("output_stats", {})

    def stamp(name: str, message: str, machinery: bool) -> None:
        if not machinery:
            _stamp_pull_error(rec, name, message)

    declared = list(job.get("outputs", []))
    pull_set = [(name, False) for name in declared]
    pull_set += [(name, True) for name in MACHINERY_OUTPUTS if name not in declared]
    for name, machinery in pull_set:
        dest = REPO / "results" / rec["run_id"] / name
        stat = stats.get(name)
        if machinery and stat is None:
            continue
        if stat is not None and stored.get(name) == stat and dest.exists():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        staging = dest.with_name(dest.name + ".pulling")
        entry = None
        if stat is not None and stat["size"] > SINGLE_FILE_CEILING_BYTES:
            res = transfer.chunked_download(session, f"{remote_out}/{name}", staging)
            if not res.get("ok"):
                stamp(name, f"chunked pull of {name} failed at {now()}: {res.get('stage', 'unknown stage')}", machinery)
                staging.unlink(missing_ok=True)
                continue
            entry = {"path": name, "bytes": res["bytes"], "sha256": res["sha256"], "route": "chunked"}
        else:
            try:
                colab("download", "-s", session, f"/content/{remote_out}/{name}", str(staging), timeout=600)
            except subprocess.TimeoutExpired:
                stamp(name, f"checkpoint pull of {name} timed out at {now()}", machinery)
                staging.unlink(missing_ok=True)
                continue
            except (SystemExit, OSError) as exc:
                # The download channel refusing or failing is a
                # failed pull, never a landed one: whatever file
                # the attempt left behind is not the output.
                stamp(name, f"checkpoint pull of {name} failed at {now()}: {exc}", machinery)
                staging.unlink(missing_ok=True)
                continue
            if staging.exists():
                entry = {"path": name, "bytes": staging.stat().st_size, "sha256": hashlib.sha256(staging.read_bytes()).hexdigest(), "route": "single"}
                if stat is not None and entry["bytes"] != stat["size"]:
                    # Pull truthfulness: a landed size that
                    # disagrees with the reader's stat for the
                    # output is not a pull — a failed or partial
                    stamp(name, f"pull of {name} landed {entry['bytes']} bytes against a remote size of {stat['size']} at {now()}", machinery)
                    staging.unlink(missing_ok=True)
                    continue
        if entry is None:
            continue
        if dest.exists() and 0 < dest.stat().st_size > entry["bytes"]:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            rotated = dest.with_name(f"{name}.rotated-{stamp}")
            suffix = 2
            while rotated.exists():
                rotated = dest.with_name(f"{name}.rotated-{stamp}-{suffix}")
                suffix += 1
            dest.rename(rotated)
            entry["rotated"] = {"to": rotated.name, "bytes": rotated.stat().st_size}
            rec["last_pull_rotation"] = f"{name} rotated to {rotated.name} at {now()}"
        staging.replace(dest)
        pulled_now.append(entry)
        if stat is not None:
            stored[name] = stat
    if pulled_now:
        rec["last_checkpoint_pull_at"] = now()
        # Accumulate into the record's pulled list, one entry
        # per path, latest pull winning: the terminal record
        # and the printed result report every output the run
        by_path = {entry["path"]: entry for entry in rec.get("pulled", [])}
        for entry in pulled_now:
            by_path[entry["path"]] = entry
        rec["pulled"] = list(by_path.values())
    return rec.get("pulled", [])


# Freshness skew for misplaced collection: a root file whose
# mtime is within this many seconds BEFORE the run's started
# stamp still counts as written during the run (fs
MISPLACED_SKEW_S = 120


def misplaced_outputs(session: str, missing: list, started_epoch: "float | None" = None) -> list:
    """Where the missing declared outputs actually sit, when
    they sit at the payload's cwd root: one bounded exec stats
    each missing name there and returns [{name, path, bytes,
    """
    if not missing:
        return []
    probe = (
        "import json, os\n"
        "BASE = '/content' if os.getcwd() == '/content' else os.getcwd()\n"
        f"NAMES = {json.dumps(list(missing))}\n"
        f"ref = {started_epoch!r}\n"
        "found = []\n"
        "for name in NAMES:\n"
        "    p = os.path.join(BASE, name)\n"
        "    if os.path.isfile(p):\n"
        "        st = os.stat(p)\n"
        f"        found.append({{'name': name, 'path': p, 'bytes': st.st_size, 'mtime': st.st_mtime, 'fresh': ref is not None and st.st_mtime >= ref - {MISPLACED_SKEW_S}}})\n"
        "print(json.dumps(found))\n"
    )
    try:
        payload = REPO / "var" / "misplaced-probe.py"
        payload.parent.mkdir(parents=True, exist_ok=True)
        payload.write_text(probe)
        r = colab("exec", "-s", session, "--timeout", "60", "-f", str(payload), timeout=90)
    except Exception:  # noqa: BLE001
        return []
    if getattr(r, "returncode", 1) != 0:
        return []
    # The real CLI's exec stdout carries a preamble (its
    # update-check notice opens with "[colab]"), so the probe's
    # JSON is read as the last line that parses as a list —
    found = None
    for line in reversed(r.stdout.splitlines()):
        try:
            parsed = json.loads(line)
        except (ValueError, json.JSONDecodeError):
            continue
        if isinstance(parsed, list):
            found = parsed
            break
    if found is None:
        return []
    wanted = set(missing)
    return [e for e in found if isinstance(e, dict) and e.get("name") in wanted]


from .output_names import MACHINERY_OUTPUTS, _manifest_outputs, _output_names, declared_outputs, normalize_manifest_outputs


def _session_records(session: str, exclude_run_id: str) -> list:
    """Every other run record on the session (any state), read
    best-effort: a corrupt or vanishing neighbour record is
    skipped, never fatal to this run's accounting."""
    return [
        other for other in _pass_records()
        if other.get("run_id") != exclude_run_id
        and other.get("session") == session
    ]


def output_name_overlaps(session: str, run_id: str, outputs: list) -> list:
    """Launch-time naming risk: this job's declared basenames
    that a LIVE run on the same session also declares, as
    [{name, shared_with}]. Declared outputs pulled from the
    """
    own = _output_names(outputs)
    if not own:
        return []
    warnings = []
    for other in _session_records(session, run_id):
        try:
            if other.get("state") in ("complete", "failed", "orphaned"):
                continue
            shared = set(own) & set(_manifest_outputs(other.get("job")))
        except Exception:  # noqa: BLE001 — advisory: a malformed neighbour record degrades to no warning, never a launch failure
            continue
        for name in sorted(shared):
            warnings.append({"name": name, "shared_with": other.get("run_id")})
    return warnings


def flag_contended_misplaced(rec: dict, session: str, misplaced: list) -> None:
    """Attribution guard on the misplaced fallback (defect
    routed: two lanes' drives on one session both
    wrote drive-result.json cwd-relative; the first finalize
    """
    own_tokens = rec.get("output_discriminators") or {}
    for entry in misplaced:
        token = entry.get("discriminator")
        if token is None:
            continue
        own = own_tokens.get(entry.get("name"))
        if own is not None and own == token:
            entry["attributed"] = True
        elif own is not None:
            entry["discriminator_mismatch"] = True
    fresh = [e for e in misplaced if e.get("fresh") and e.get("mtime") is not None and e.get("discriminator") is None]
    if not fresh:
        return
    others = _session_records(session, rec.get("run_id"))
    if not others:
        return
    now_epoch = time.time()
    for entry in fresh:
        for other in others:
            if entry["name"] not in _manifest_outputs(other.get("job")):
                continue
            start = epoch(other.get("started_at"))
            if start is None:
                continue
            if is_terminal_face(other):
                # A terminal run's window is closed: it ends at
                # its evidence — finished_at, else the freshest
                # collector evidence, else its start — never at
                end = epoch(other.get("finished_at")) or epoch(other.get("last_evidence_at")) or epoch(other.get("collector_at")) or start
            else:
                end = now_epoch
            if start - MISPLACED_SKEW_S <= entry["mtime"] <= end + MISPLACED_SKEW_S:
                entry["contended"] = True
                entry["contended_with"] = other.get("run_id")
                break


def collect_misplaced(rec: dict, session: str, misplaced: list) -> list:
    """Pull the FRESH misplaced outputs into results/<run_id>/,
    under the same truthfulness rules as the out-dir pull
    (staging sibling, landed size must equal the probed size,
    """
    collected = []
    for entry in misplaced:
        entry["collected"] = False
        if entry.get("contended"):
            # Attribution is genuinely ambiguous (two live
            # writers, one shared name): named on the record,
            # never delivered as this run's output.
            continue
        if entry.get("discriminator_mismatch"):
            # The entry's discriminator is another run's:
            # the token decides, whatever the mtime says.
            continue
        if not entry.get("fresh") and not entry.get("attributed"):
            continue
        name = entry["name"]
        dest = REPO / "results" / rec["run_id"] / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        staging = dest.with_name(dest.name + ".pulling")
        new_entry = None
        if entry["bytes"] > SINGLE_FILE_CEILING_BYTES:
            res = transfer.chunked_download(session, name, staging)
            if res.get("ok"):
                new_entry = {"path": name, "bytes": res["bytes"], "sha256": res["sha256"], "route": "misplaced-chunked"}
            else:
                _stamp_pull_error(rec, name, f"misplaced pull of {name} failed at {now()}: chunked stage {res.get('stage', 'unknown stage')}")
                staging.unlink(missing_ok=True)
                continue
        else:
            try:
                # Addressed at the session root, as the out-dir
                # pull addresses its files (/content/<name>):
                # the probed path is where the probe found the
                colab("download", "-s", session, f"/content/{name}", str(staging), timeout=600)
            except Exception as exc:  # noqa: BLE001 — a failed pull is a noted absence, never a landed file
                _stamp_pull_error(rec, name, f"misplaced pull of {name} failed at {now()}: {exc}")
                staging.unlink(missing_ok=True)
                continue
            if staging.exists():
                landed = staging.stat().st_size
                if landed != entry["bytes"]:
                    _stamp_pull_error(rec, name, f"misplaced pull of {name} landed {landed} bytes against a probed size of {entry['bytes']} at {now()}")
                    staging.unlink(missing_ok=True)
                    continue
                new_entry = {"path": name, "bytes": landed, "sha256": hashlib.sha256(staging.read_bytes()).hexdigest(), "route": "misplaced"}
        if new_entry is None:
            continue
        if dest.exists() and 0 < dest.stat().st_size > new_entry["bytes"]:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            rotated = dest.with_name(f"{name}.rotated-{stamp}")
            suffix = 2
            while rotated.exists():
                rotated = dest.with_name(f"{name}.rotated-{stamp}-{suffix}")
                suffix += 1
            dest.rename(rotated)
            new_entry["rotated"] = {"to": rotated.name, "bytes": rotated.stat().st_size}
            rec["last_pull_rotation"] = f"{name} rotated to {rotated.name} at {now()}"
        staging.replace(dest)
        entry["collected"] = True
        collected.append(new_entry)
    if collected:
        by_path = {e["path"]: e for e in rec.get("pulled", [])}
        for e in collected:
            by_path[e["path"]] = e
        rec["pulled"] = list(by_path.values())
    return collected


def finalize_run(rec: dict, job: dict, session: str, remote_out: str, reader_state: dict, usage_before, hold: bool = True) -> tuple[int, dict]:
    """The terminal tail, shared by the foreground poll loop and
    --poll: final pull, the payload's own exit code, the terminal
    record + its one outbox event. Returns (exit_code, result).
    """
    if results_route(rec) == "bucket":
        # The bucket form's finalize is the collector's
        # bucket settle (records_collector.settle_from_
        # bucket via execute_poll's bucket path); a pull
        # finalize on a bucket-declared run is a refused
        # leg, named on the result.
        return 2, {
            "run_id": rec["run_id"], "state": "failed",
            "error": "pull refused: this run declared the bucket route — its completion settles from the bucket-side marker, and no pull leg rides it",
        }
    if results_route(rec) == "branch":
        # The results-branch form (owner ruling):
        # the run's outputs return on its home repo's results
        # branch, pushed venue-side; the finalize verifies
        from .results_verify import finalize_results_branch

        return finalize_results_branch(rec, job, session, remote_out, reader_state, usage_before, hold=hold)
    # Per-pass failure evidence for the collection partition
    # below: only this pass's pull attempts may hold the run.
    rec["pull_failures"] = {}
    pulled = pull_outputs(rec, job, session, remote_out, reader_state)
    # Declared-vs-pulled accounting: a payload can exit 0 with
    # declared artifacts unwritten (or written outside its out
    # dir), and until this was computed the run read "complete"
    missing = [name for name in job.get("outputs", []) if name not in {entry["path"] for entry in pulled}]
    # Misplaced naming + guarded collection: a missing output
    # that sits at the payload's cwd root is named with its
    # path and size beside the shortfall — the usual cause is
    started_epoch = None
    try:
        started_epoch = datetime.fromisoformat(str(rec.get("started_at"))).timestamp()
    except (TypeError, ValueError):
        started_epoch = None
    misplaced = misplaced_outputs(session, missing, started_epoch) if missing else []
    if misplaced:
        # Per-run output discriminators, where the reader's
        # stat supplies them (the adapter contract's
        # OutputStat.discriminator): the attribution tokens
        stats = (reader_state or {}).get("outputs") or {}
        discriminators = {
            name: st["discriminator"]
            for name, st in stats.items()
            if isinstance(st, dict) and st.get("discriminator") is not None
        }
        if discriminators:
            rec["output_discriminators"] = discriminators
        flag_contended_misplaced(rec, session, misplaced)
        collected = collect_misplaced(rec, session, misplaced)
        if collected:
            pulled = rec.get("pulled", [])
            missing = [name for name in missing if name not in {e["path"] for e in collected}]
        rec["misplaced_outputs"] = misplaced
    if missing:
        rec["missing_outputs"] = missing
    # Empty-output accounting (the reversed polarity of the
    # missing case): an output can be present in the pull and
    # still be wrong — 0 bytes where the reader sizes the remote
    final_stats = (reader_state or {}).get("outputs") or {}
    empty = [
        entry["path"]
        for entry in pulled
        if entry["bytes"] == 0 and (final_stats.get(entry["path"]) or {}).get("size", 0) > 0
    ]
    if empty:
        rec["empty_outputs"] = empty
    # Collection hold: partition the shortfall. An output that
    # probes PRESENT remotely — a fresh misplaced entry, a
    # reader-sized out-dir file, a held 0-byte pull against a
    failures = rec.get("pull_failures") or {}
    present_uncollected = set(empty)
    for entry in misplaced:
        if (entry.get("fresh") or entry.get("attributed")) and not entry.get("contended") and not entry.get("collected") and entry["name"] in failures:
            present_uncollected.add(entry["name"])
    for name in missing:
        if (final_stats.get(name) or {}).get("size", 0) > 0 and name in failures:
            present_uncollected.add(name)
    present_uncollected &= set(missing) | set(empty)
    if present_uncollected and hold:
        rec["collection_pending"] = sorted(present_uncollected)
        rec.setdefault("collection_since", now())
        save_collector_evidence(rec, rec.get("caller"))
        result = {"run_id": rec["run_id"], "state": "collecting", "collection_pending": sorted(present_uncollected), "pulled": pulled}
        if missing:
            result["missing_outputs"] = missing
        if misplaced:
            result["misplaced_outputs"] = misplaced
        return 3, result
    if present_uncollected:
        # The caller declined the hold (the foreground loop's
        # bound expired): the close proceeds, but the record
        # names the collection failure as its own fact, apart
        rec["collection_failed"] = sorted(present_uncollected)
    rec.pop("collection_pending", None)
    rec.pop("collection_since", None)
    exit_code = (reader_state.get("checkpoint") or {}).get("exit_code")
    if exit_code is None:
        exit_code = reader_state.get("exit_stamp")
    try:
        usage_after = colab("usage", timeout=120).stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        # Accounting context only: a usage read that times out
        # must never strand a run at its finalize step — and
        # neither may a transiently missing CLI plant (the
        usage_after = ""
    if exit_code not in (None, 0):
        mark_terminal(rec, "failed", finished_at=now(), error=f"job payload exited {exit_code}", pulled=pulled, usage_before=usage_before, usage_after=usage_after)
        result = {"run_id": rec["run_id"], "state": "failed", "error": rec["error"], "pulled": pulled}
    elif job.get("outputs") and not pulled and not rec.get("collection_failed"):
        # Total collection shortfall (launch-path plan,
        # Step 4): the payload exited 0, every declared
        # output stands uncollected, and no collection
        contended = {e["name"]: e.get("contended_with") for e in misplaced if e.get("contended")}
        names = ", ".join(
            f"{name} (contended with {contended[name]})" if name in contended else name
            for name in sorted(set(missing) | set(empty)))
        mark_terminal(rec, "failed", finished_at=now(), error=f"payload exited 0 but collected none of its {len(job['outputs'])} declared outputs: {names}", pulled=pulled, usage_before=usage_before, usage_after=usage_after)
        result = {"run_id": rec["run_id"], "state": "failed", "error": rec["error"], "pulled": pulled}
    else:
        mark_terminal(rec, "complete", finished_at=now(), pulled=pulled, usage_before=usage_before, usage_after=usage_after)
        result = {"run_id": rec["run_id"], "state": "complete", "pulled": pulled}
    if missing:
        result["missing_outputs"] = missing
    if misplaced:
        result["misplaced_outputs"] = misplaced
    if empty:
        result["empty_outputs"] = empty
    if rec.get("collection_failed"):
        result["collection_failed"] = rec["collection_failed"]
    return (1 if result["state"] == "failed" else 0), result


def _refinalize_collection(rec: dict, session: str) -> None:
    """One re-finalize of a terminal record's collection
    leg: re-probe its still-missing declared outputs at the
    session root, re-flag contention against the windows as
    """
    declared = _manifest_outputs(rec.get("job"))
    if not declared:
        return
    pulled_paths = {e.get("path") for e in rec.get("pulled") or []}
    missing = [name for name in declared if name not in pulled_paths]
    if not missing:
        return
    misplaced = misplaced_outputs(session, missing, epoch(rec.get("started_at")))
    if not misplaced:
        return
    flag_contended_misplaced(rec, session, misplaced)
    collect_misplaced(rec, session, misplaced)
    by_name = {e.get("name"): e for e in rec.get("misplaced_outputs") or []}
    for entry in misplaced:
        by_name[entry.get("name")] = entry
    rec["misplaced_outputs"] = list(by_name.values())
    pulled_paths = {e.get("path") for e in rec.get("pulled") or []}
    still_missing = [name for name in declared if name not in pulled_paths]
    if still_missing:
        rec["missing_outputs"] = still_missing
    else:
        rec.pop("missing_outputs", None)
    save_collector_evidence(rec, rec.get("caller"))


def _reoffer_contended(terminal_rec: dict) -> None:
    """Settlement-order re-offer (residuals plan item (b)),
    registered on every terminal transition: terminal
    siblings on the same session whose misplaced entries
    """
    session = terminal_rec.get("session")
    if not session or terminal_rec.get("venue") == "local":
        return
    for sibling in _session_records(session, terminal_rec.get("run_id")):
        if not is_terminal_face(sibling):
            continue
        entries = sibling.get("misplaced_outputs") or []
        if any(e.get("contended") and not e.get("collected") for e in entries):
            _refinalize_collection(sibling, session)


register_terminal_hook(_reoffer_contended)
