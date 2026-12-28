"""The venue-state sampler leaf (sync/runner/venue_sample.py):
the probe payload's parser, the /proc stat reader, the tree
CPU sum, and the JSON-lines sample store.

Dummy-first by construction: every fixture below is recorded
probe output in the payload's exact line format, and the tree
walk is pinned through the pure sum_tree_cpu helper over
hand-built stat maps — no /proc, no venue, no network.
"""

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

vs = load_module("venue_sample_unit", REPO / "sync" / "runner" / "venue_sample.py")

AT = "2026-01-01T00:00:00+00:00"

FIXTURE_ADVANCING = """\
PIDS 812 1024
JOB gate-a-20260101T000000Z 4101 1 50213
JOB gate-b-20260101T000000Z 4207 1 918
"""

FIXTURE_VANISHED = """\
PIDS 7 1024
JOB gate-a-20260101T000000Z 4101 0 0
"""

FIXTURE_UNLIMITED = """\
PIDS 7 max
"""

FIXTURE_DISK = """\
PIDS 812 1024
DISK root 52428800
DISK workspace 1048576
JOB gate-a-20260101T000000Z 4101 1 50213
"""

FIXTURE_DISK_PARTIAL = """\
PIDS 812 1024
DISK root notakb
DISK cellar 1048576
"""

FIXTURE_MEMORY = """\
PIDS 812 1024
MEM 1610612736 17179869184
JOB gate-a-20260101T000000Z 4101 1 50213 268435456
JOB gate-b-20260101T000000Z 4207 1 918 67108864
"""

FIXTURE_MEMORY_UNLIMITED = """\
PIDS 7 1024
MEM 536870912 max
"""

FIXTURE_MEMORY_MALFORMED = """\
PIDS 812 1024
MEM notabytes 17179869184
JOB gate-a-20260101T000000Z 4101 1 50213 notrss
JOB gate-b-20260101T000000Z 4207 1 918 67108864
"""

FIXTURE_MALFORMED = """\
PIDS 812 1024
this line is not a probe line
JOB only-three 4101 1
JOB gate-x notapid 1 500
JOB gate-y 4102 maybe 500
JOB gate-z 4103 1 noticks
ERR pids cgroup files unreadable

JOB gate-a-20260101T000000Z 4101 1 50213
"""


def test_parse_two_advancing_jobs():
    sample = vs.parse_sample(FIXTURE_ADVANCING, "host-a", AT)
    assert sample["venue"] == "host-a"
    assert sample["at"] == AT
    assert sample["pids_current"] == 812
    assert sample["pids_max"] == 1024
    assert sample["errors"] == []
    assert sample["jobs"] == [
        {
            "run_id": "gate-a-20260101T000000Z",
            "root_pid": 4101,
            "tree_alive": True,
            "cpu_ticks": 50213,
            "rss_bytes": None,
        },
        {
            "run_id": "gate-b-20260101T000000Z",
            "root_pid": 4207,
            "tree_alive": True,
            "cpu_ticks": 918,
            "rss_bytes": None,
        },
    ]


def test_parse_vanished_tree_reads_dead_with_zero_ticks():
    sample = vs.parse_sample(FIXTURE_VANISHED, "host-b", AT)
    assert sample["pids_current"] == 7
    assert sample["jobs"] == [
        {
            "run_id": "gate-a-20260101T000000Z",
            "root_pid": 4101,
            "tree_alive": False,
            "cpu_ticks": 0,
            "rss_bytes": None,
        }
    ]


def test_parse_unlimited_pids_max_is_none():
    sample = vs.parse_sample(FIXTURE_UNLIMITED, "host-a", AT)
    assert sample["pids_current"] == 7
    assert sample["pids_max"] is None
    assert sample["jobs"] == []


def test_parse_malformed_lines_ignored_not_fatal():
    sample = vs.parse_sample(FIXTURE_MALFORMED, "host-a", AT)
    assert sample["pids_current"] == 812
    assert sample["pids_max"] == 1024
    assert sample["errors"] == ["pids cgroup files unreadable"]
    assert [job["run_id"] for job in sample["jobs"]] == ["gate-a-20260101T000000Z"]


def test_parse_empty_output_is_an_empty_sample():
    sample = vs.parse_sample("", "host-a", AT)
    assert sample["pids_current"] is None
    assert sample["pids_max"] is None
    assert sample["jobs"] == []
    assert sample["errors"] == []


def test_parse_cores_line_lands_the_venues_core_count():
    # The contention floor prices against the venue's own
    # core count: the probe's CORES line (nproc) lands as
    # the sample's cores, and no line reads as honest
    # absence, never a default.
    sample = vs.parse_sample("CORES 16\nPIDS 3 4096\n", "host-a", AT)
    assert sample["cores"] == 16
    sample = vs.parse_sample("PIDS 3 4096\n", "host-a", AT)
    assert sample["cores"] is None


def test_parse_disk_lines_land_as_used_kb():
    sample = vs.parse_sample(FIXTURE_DISK, "host-a", AT)
    assert sample["disk_root_used_kb"] == 52428800
    assert sample["disk_workspace_used_kb"] == 1048576


def test_parse_absent_disk_lines_stay_none():
    sample = vs.parse_sample(FIXTURE_ADVANCING, "host-a", AT)
    assert sample["disk_root_used_kb"] is None
    assert sample["disk_workspace_used_kb"] is None


def test_parse_malformed_disk_lines_ignored_not_fatal():
    sample = vs.parse_sample(FIXTURE_DISK_PARTIAL, "host-a", AT)
    assert sample["disk_root_used_kb"] is None
    assert sample["disk_workspace_used_kb"] is None


def test_parse_memory_line_and_job_rss_land():
    sample = vs.parse_sample(FIXTURE_MEMORY, "host-a", AT)
    assert sample["memory_current_bytes"] == 1610612736
    assert sample["memory_max_bytes"] == 17179869184
    assert sample["jobs"] == [
        {
            "run_id": "gate-a-20260101T000000Z",
            "root_pid": 4101,
            "tree_alive": True,
            "cpu_ticks": 50213,
            "rss_bytes": 268435456,
        },
        {
            "run_id": "gate-b-20260101T000000Z",
            "root_pid": 4207,
            "tree_alive": True,
            "cpu_ticks": 918,
            "rss_bytes": 67108864,
        },
    ]


def test_parse_memory_unlimited_limit_is_none():
    sample = vs.parse_sample(FIXTURE_MEMORY_UNLIMITED, "host-a", AT)
    assert sample["memory_current_bytes"] == 536870912
    assert sample["memory_max_bytes"] is None


def test_parse_absent_memory_reads_none_not_zero():
    # The pre-memory probe form (five-field JOB lines, no
    # MEM line) still parses entire: every memory face is
    # None — honest absence, never 0-for-missing.
    sample = vs.parse_sample(FIXTURE_ADVANCING, "host-a", AT)
    assert sample["memory_current_bytes"] is None
    assert sample["memory_max_bytes"] is None
    assert [job["rss_bytes"] for job in sample["jobs"]] == [None, None]


def test_parse_malformed_memory_lines_ignored_not_fatal():
    sample = vs.parse_sample(FIXTURE_MEMORY_MALFORMED, "host-a", AT)
    assert sample["memory_current_bytes"] is None
    assert sample["memory_max_bytes"] == 17179869184
    # The JOB line whose rss field is not a number is
    # malformed and drops; the well-formed one lands.
    assert [job["run_id"] for job in sample["jobs"]] == [
        "gate-b-20260101T000000Z"
    ]


# Synthetic budgets for the disk-block pins: the figures
# are the test's own, never an instance's real budget.
BUDGET = {"warn_gb": 10, "stop_gb": 12}
GB_KB = 1048576


def _disk_sample(root_kb, workspace_kb=None):
    return {"disk_root_used_kb": root_kb, "disk_workspace_used_kb": workspace_kb}


def test_disk_block_ok_below_warn():
    block = vs.disk_block(_disk_sample(9 * GB_KB, 2 * GB_KB), BUDGET)
    assert block == {
        "root_used_gb": 9.0,
        "workspace_used_gb": 2.0,
        "warn_gb": 10,
        "stop_gb": 12,
        "state": "ok",
    }


def test_disk_block_warn_at_the_warn_figure():
    block = vs.disk_block(_disk_sample(10 * GB_KB), BUDGET)
    assert block["state"] == "warn"
    assert block["root_used_gb"] == 10.0
    assert block["workspace_used_gb"] is None


def test_disk_block_warn_below_stop():
    block = vs.disk_block(_disk_sample(int(11.9 * GB_KB)), BUDGET)
    assert block["state"] == "warn"


def test_disk_block_stop_at_the_stop_figure():
    block = vs.disk_block(_disk_sample(12 * GB_KB), BUDGET)
    assert block["state"] == "stop"


def test_disk_block_stop_above_the_stop_figure():
    block = vs.disk_block(_disk_sample(40 * GB_KB), BUDGET)
    assert block["state"] == "stop"


def test_disk_block_no_budget_no_block():
    assert vs.disk_block(_disk_sample(40 * GB_KB), None) is None
    assert vs.disk_block(_disk_sample(40 * GB_KB), {}) is None


def test_disk_block_no_root_reading_no_block():
    assert vs.disk_block(_disk_sample(None, 2 * GB_KB), BUDGET) is None


def test_load_disk_thresholds_reads_the_seed(tmp_path):
    (tmp_path / "disk-thresholds.json").write_text(
        json.dumps(
            {
                "venue-a": {"warn_gb": 10, "stop_gb": 12},
                "venue-b": {"warn_gb": 20.5, "stop_gb": 24},
                "venue-c": {"warn_gb": "soon"},
                "venue-d": "unmeasured",
            }
        )
    )
    assert vs.load_disk_thresholds(tmp_path) == {
        "venue-a": {"warn_gb": 10, "stop_gb": 12},
        "venue-b": {"warn_gb": 20.5, "stop_gb": 24},
    }


def test_load_disk_thresholds_absent_or_malformed_seed_is_empty(tmp_path):
    assert vs.load_disk_thresholds(tmp_path) == {}
    (tmp_path / "disk-thresholds.json").write_text("not json")
    assert vs.load_disk_thresholds(tmp_path) == {}
    (tmp_path / "disk-thresholds.json").write_text(json.dumps([1, 2]))
    assert vs.load_disk_thresholds(tmp_path) == {}


def test_carried_disk_block_rides_with_the_samples_stamp():
    block = {
        "root_used_gb": 11.0,
        "workspace_used_gb": 1.0,
        "warn_gb": 10,
        "stop_gb": 12,
        "state": "warn",
    }
    prev = {"venue": "venue-a", "state": "advancing", "sampled_at": AT, "disk": block}
    carried = vs.carried_disk_block(prev)
    assert carried == {**block, "disk_sampled_at": AT}


def test_carried_disk_block_keeps_the_original_stamp_when_carried_twice():
    block = {
        "root_used_gb": 11.0,
        "workspace_used_gb": None,
        "warn_gb": 10,
        "stop_gb": 12,
        "state": "warn",
        "disk_sampled_at": AT,
    }
    dark = {
        "venue": "venue-a",
        "state": "unreachable",
        "sampled_at": "2026-01-01T01:00:00+00:00",
        "disk": block,
    }
    assert vs.carried_disk_block(dark)["disk_sampled_at"] == AT


def test_carried_disk_block_absent_is_none():
    assert vs.carried_disk_block({"venue": "venue-a", "sampled_at": AT}) is None
    assert vs.carried_disk_block(None) is None
    assert vs.carried_disk_block({"disk": "not-a-block"}) is None


def test_carried_jobs_block_holds_jobs_at_unreachable():
    prev = {
        "venue": "venue-a",
        "state": "advancing",
        "sampled_at": AT,
        "jobs": [
            {"run_id": "run-a", "caller": "specimen", "root_pid": 4242,
             "tree_alive": True, "cpu_s": 12.0, "cpu_delta_s": 3.0,
             "verdict": "advancing"},
            {"run_id": "run-b", "caller": "specimen", "root_pid": 4343,
             "tree_alive": True, "cpu_s": 9.0, "cpu_delta_s": 0.0,
             "verdict": "wedged"},
        ],
    }
    carried = vs.carried_jobs_block(prev)
    assert [j["run_id"] for j in carried] == ["run-a", "run-b"]
    assert [j["verdict"] for j in carried] == ["unreachable", "unreachable"]
    # The held job keeps its last known readings; the
    # previous state's own dicts are not mutated.
    assert carried[0]["cpu_s"] == 12.0
    assert prev["jobs"][0]["verdict"] == "advancing"


def test_carried_jobs_block_absent_or_malformed_is_empty():
    assert vs.carried_jobs_block(None) == []
    assert vs.carried_jobs_block({"venue": "venue-a"}) == []
    assert vs.carried_jobs_block({"jobs": "not-a-list"}) == []
    assert vs.carried_jobs_block({"jobs": []}) == []


def test_unreachable_since_anchors_at_the_first_dark_sample():
    first_dark = {"state": "unreachable", "unreachable_since": AT}
    later = "2026-01-01T02:00:00+00:00"
    assert vs.unreachable_since(first_dark, later) == AT
    assert vs.unreachable_since({"state": "advancing"}, later) == later
    assert vs.unreachable_since(None, later) == later
    assert vs.unreachable_since({"state": "unreachable"}, later) == later


def _stat_line(pid, comm, ppid, utime, stime):
    # Fields after the comm: state(3) then ppid(4), nine more
    # fixed fields (5..13), utime(14), stime(15).
    tail = ["S", str(ppid)] + ["0"] * 9 + [str(utime), str(stime)]
    return f"{pid} ({comm}) " + " ".join(tail)


def test_parse_stat_plain():
    parsed = vs.parse_stat(_stat_line(4101, "python3", 1, 300, 25))
    assert parsed == (4101, (1, 300, 25))


def test_parse_stat_comm_with_spaces_and_parens():
    parsed = vs.parse_stat(_stat_line(4102, "worker (x) y", 4101, 111, 222))
    assert parsed == (4102, (4101, 111, 222))


def test_parse_stat_malformed_is_none():
    assert vs.parse_stat("not a stat line") is None
    assert vs.parse_stat("4101 (python3) S 1 0") is None
    assert vs.parse_stat("") is None


def test_sum_tree_cpu_default_roots():
    stat_by_pid = {
        1: (0, 10, 5),
        2: (1, 20, 0),
        3: (1, 1, 1),
        4: (2, 100, 100),
        9: (0, 7, 3),
    }
    assert vs.sum_tree_cpu(stat_by_pid) == {1: 237, 9: 10}


def test_sum_tree_cpu_explicit_roots():
    stat_by_pid = {
        1: (0, 10, 5),
        2: (1, 20, 0),
        4: (2, 100, 100),
    }
    assert vs.sum_tree_cpu(stat_by_pid, roots=[2]) == {2: 220}
    assert vs.sum_tree_cpu(stat_by_pid, roots=[999]) == {999: 0}


def test_sum_tree_cpu_cycle_terminates():
    stat_by_pid = {1: (2, 5, 5), 2: (1, 7, 7)}
    assert vs.sum_tree_cpu(stat_by_pid, roots=[1]) == {1: 24}


def test_parse_statm_plain():
    # statm fields are page counts: size, resident, shared,
    # text, lib, data, dirty — the resident is the second.
    assert vs.parse_statm("2500 640 100 12 0 900 0") == 640


def test_parse_statm_malformed_is_none():
    assert vs.parse_statm("not a statm line") is None
    assert vs.parse_statm("2500") is None
    assert vs.parse_statm("") is None


def test_sum_tree_rss_default_roots():
    stat_by_pid = {
        1: (0, 10, 5),
        2: (1, 20, 0),
        3: (1, 1, 1),
        4: (2, 100, 100),
        9: (0, 7, 3),
    }
    resident_by_pid = {1: 100, 2: 50, 3: 25, 4: 10, 9: 7}
    assert vs.sum_tree_rss(resident_by_pid, stat_by_pid) == {1: 185, 9: 7}


def test_sum_tree_rss_explicit_roots():
    stat_by_pid = {
        1: (0, 10, 5),
        2: (1, 20, 0),
        4: (2, 100, 100),
    }
    resident_by_pid = {1: 100, 2: 50, 4: 10}
    assert vs.sum_tree_rss(resident_by_pid, stat_by_pid, roots=[2]) == {2: 60}
    assert vs.sum_tree_rss(resident_by_pid, stat_by_pid, roots=[999]) == {999: 0}


def test_sum_tree_rss_vanished_pid_contributes_zero():
    # Pid 4 stands in the tree (its stat read landed) with
    # no resident reading — it vanished between the
    # probe's two reads of it. The sum completes over the
    # surviving pids; the vanished one contributes zero.
    stat_by_pid = {
        1: (0, 10, 5),
        2: (1, 20, 0),
        4: (2, 100, 100),
    }
    resident_by_pid = {1: 100, 2: 50}
    assert vs.sum_tree_rss(resident_by_pid, stat_by_pid) == {1: 150}


def test_sum_tree_rss_cycle_terminates():
    stat_by_pid = {1: (2, 5, 5), 2: (1, 7, 7)}
    resident_by_pid = {1: 30, 2: 12}
    assert vs.sum_tree_rss(resident_by_pid, stat_by_pid, roots=[1]) == {1: 42}


def test_capacity_live_value_wins_over_declared():
    sample = {"pids_max": 2048}
    assert vs.effective_pids_capacity(sample, "local") == 2048


def test_capacity_declared_fallback_when_live_unreadable():
    # The declared value for a standing local shape is the
    # template ceiling (4096), basis "declared" — the 1024
    # pre-template value survives only as the labelled
    # fallback for a local-class shape the table does not
    # carry, basis "fallback", never as a standing budget.
    assert vs.effective_pids_capacity({"pids_max": None}, "local") == 4096
    assert vs.effective_pids_capacity({"pids_max": None}, "local-compact") == 4096
    assert vs.effective_pids_capacity({"pids_max": None}, "unknown-shape") is None
    assert vs.effective_pids_capacity({"pids_max": None}) is None
    assert vs.pids_capacity_face({"pids_max": 2048}, "local") == {
        "pids": 2048,
        "pids_basis": "live",
    }
    assert vs.pids_capacity_face({"pids_max": None}, "local") == {
        "pids": 4096,
        "pids_basis": "declared",
    }
    assert vs.pids_capacity_face({"pids_max": None}, "local-retired") == {
        "pids": 1024,
        "pids_basis": "fallback",
    }
    assert vs.pids_capacity_face({"pids_max": None}, "unknown-shape") == {
        "pids": None,
        "pids_basis": None,
    }


def test_probe_command_shape():
    command = vs.build_probe_command()
    assert isinstance(command, str)
    assert "pids.current" in command
    assert "pids.max" in command
    assert "root.pid" in command
    assert "PIDS" in command and "JOB" in command and "ERR" in command
    assert "DISK" in command and "statvfs" in command


def test_probe_command_reads_the_memory_faces():
    command = vs.build_probe_command()
    assert "memory.current" in command
    assert "memory.max" in command
    assert "MEM" in command
    assert "statm" in command
    assert "SC_PAGE_SIZE" in command


def _stub_writer(path, data):
    """The test's own staged writer (stage + replace), passed
    to SampleStore as writer= — the by-path load has no package
    context for the foundation seam."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def test_store_append_and_last_two(tmp_path):
    store = vs.SampleStore(root=tmp_path, writer=_stub_writer)
    first = vs.parse_sample(FIXTURE_ADVANCING, "host-a", AT)
    second = vs.parse_sample(FIXTURE_VANISHED, "host-a", AT)
    third = vs.parse_sample(FIXTURE_UNLIMITED, "host-a", AT)
    path = store.append(first)
    assert path == tmp_path / "venue-samples-host-a.jsonl"
    store.append(second)
    assert store.last_two("host-a") == [first, second]
    store.append(third)
    assert store.last_two("host-a") == [second, third]
    lines = path.read_text().splitlines()
    assert [json.loads(line)["venue"] for line in lines] == ["host-a"] * 3


def _big_sample(venue, marker, size):
    sample = vs.parse_sample(FIXTURE_VANISHED, venue, AT)
    sample["pad"] = marker * size
    return sample


def test_store_append_bounds_oversized_history(tmp_path):
    store = vs.SampleStore(root=tmp_path, writer=_stub_writer)
    path = store.path_for("host-a")
    chunk = vs.MAX_STORE_BYTES // 4
    seeded = [_big_sample("host-a", "a", chunk) for _ in range(6)]
    for sample in seeded:
        store.append(sample)
        assert path.stat().st_size <= vs.MAX_STORE_BYTES
    newest = _big_sample("host-a", "b", chunk)
    store.append(newest)
    assert path.stat().st_size <= vs.MAX_STORE_BYTES
    assert store.last_two("host-a") == [seeded[-1], newest]


def test_store_append_keeps_a_single_oversized_sample(tmp_path):
    store = vs.SampleStore(root=tmp_path, writer=_stub_writer)
    big = _big_sample("host-b", "x", vs.MAX_STORE_BYTES * 2)
    store.append(big)
    assert store.last_two("host-b") == [big]
    newer = vs.parse_sample(FIXTURE_ADVANCING, "host-b", AT)
    store.append(newer)
    assert store.last_two("host-b") == [big, newer]


def test_store_append_small_history_grows_line_by_line(tmp_path):
    store = vs.SampleStore(root=tmp_path, writer=_stub_writer)
    path = store.path_for("host-a")
    for _ in range(3):
        before = len(path.read_text().splitlines()) if path.exists() else 0
        store.append(vs.parse_sample(FIXTURE_VANISHED, "host-a", AT))
        assert len(path.read_text().splitlines()) == before + 1


def test_store_last_two_missing_and_single(tmp_path):
    store = vs.SampleStore(root=tmp_path, writer=_stub_writer)
    assert store.last_two("host-b") == []
    only = vs.parse_sample(FIXTURE_VANISHED, "host-b", AT)
    store.append(only)
    assert store.last_two("host-b") == [only]


def test_store_files_are_per_venue(tmp_path):
    store = vs.SampleStore(root=tmp_path, writer=_stub_writer)
    store.append(vs.parse_sample(FIXTURE_ADVANCING, "host-a", AT))
    store.append(vs.parse_sample(FIXTURE_VANISHED, "host-b", AT))
    assert store.last_two("host-a")[0]["pids_current"] == 812
    assert store.last_two("host-b")[0]["pids_current"] == 7
