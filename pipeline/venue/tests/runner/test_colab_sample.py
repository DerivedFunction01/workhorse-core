"""The Colab process read leaf (sync/runner/colab_sample.py):
the kernel-exec payload's builder and its parser.

Dummy-first by construction: every fixture below is
recorded-shape probe output in the payload's exact line
format — no venue, no kernel, no network. The pins hold
the read's shape: a JOB line lands the process face in
the sampler's field order, a PROGRESS line lands the
payload-progress stamp on its run's entry (an entry the
line alone creates carries the payload face and no
process face), HZ lands the session's clock rate, ERR
lines collect, and malformed lines are ignored, never
fatal — kernel noise rides the same stdout. The builder
pins hold the census it stamps in: the candidates with
their records' output-tree names, and the walk's form
(/proc, root.pid membership, the descendant sum).
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

cs = load_module("colab_sample_unit", REPO / "sync" / "runner" / "colab_sample.py")

FIXTURE_READ = """\
HZ 100
JOB gate-a-20260101T000000Z 4101 1 50213 2048
PROGRESS gate-a-20260101T000000Z 1767225600
JOB gate-b-20260101T000000Z 4207 0 0 0
ERR gate-c-20260101T000000Z root.pid unreadable
"""


def test_parse_lands_the_process_and_payload_faces():
    read = cs.parse_colab_probe(FIXTURE_READ)
    assert read["hz"] == 100
    job = read["jobs"]["gate-a-20260101T000000Z"]
    assert job == {
        "root_pid": 4101,
        "tree_alive": True,
        "cpu_ticks": 50213,
        "rss_bytes": 2048,
        "payload_progress_at": 1767225600,
    }
    dead = read["jobs"]["gate-b-20260101T000000Z"]
    assert dead["tree_alive"] is False
    assert dead["cpu_ticks"] == 0
    assert "payload_progress_at" not in dead
    assert read["errors"] == ["gate-c-20260101T000000Z root.pid unreadable"]


def test_parse_progress_only_entry_carries_no_process_face():
    read = cs.parse_colab_probe("PROGRESS gate-a-20260101T000000Z 1767225600\n")
    entry = read["jobs"]["gate-a-20260101T000000Z"]
    assert entry == {"payload_progress_at": 1767225600}
    assert "tree_alive" not in entry


def test_parse_tolerates_noise_and_malformed_lines():
    text = (
        "some kernel banner\n"
        "HZ fast\n"
        "JOB gate-a-20260101T000000Z x 1 2 3\n"
        "JOB gate-a-20260101T000000Z 4101 2 50213 2048\n"
        "PROGRESS gate-a-20260101T000000Z later\n"
        "JOB gate-a-20260101T000000Z 4101 1 50213 2048\n"
    )
    read = cs.parse_colab_probe(text)
    assert read["hz"] is None
    job = read["jobs"]["gate-a-20260101T000000Z"]
    assert job["cpu_ticks"] == 50213
    assert "payload_progress_at" not in job
    assert read["errors"] == []


def test_parse_empty_output_is_an_empty_read():
    read = cs.parse_colab_probe("")
    assert read == {"hz": None, "jobs": {}, "errors": []}


def test_builder_stamps_the_census_and_the_walk_form():
    script = cs.build_colab_probe_script(
        [
            {"run_id": "gate-a-20260101T000000Z", "remote_out": "gatejob-out-gate-a-20260101T000000Z"},
            {"run_id": "gate-b-20260101T000000Z", "remote_out": None},
        ]
    )
    assert "gate-a-20260101T000000Z" in script
    assert "gatejob-out-gate-a-20260101T000000Z" in script
    assert "gate-b-20260101T000000Z" in script
    # The walk's form: one /proc snapshot, root.pid
    # membership, the descendant sum — and the payload
    # compiles as the standalone script it is shipped as.
    assert 'Path("/proc")' in script
    assert "root.pid" in script
    assert "children" in script
    compile(script, "colab-probe", "exec")
