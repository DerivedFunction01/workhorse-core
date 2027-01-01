"""The bucket rotation over an in-memory transport:
writes land in the active generation, reads resolve
across the overlap, the retired generation wiped."""

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "sync"))

from runner import bucket  # noqa: E402
from runner.bucket_hf import HfBucketBackend  # noqa: E402

PERIOD = bucket.tunables.value("bucket_rotation_period_s")
OVERLAP = bucket.tunables.value("bucket_rotation_overlap_s")
# A stamp deep inside one period, and one just after the
# next rotation boundary.
T_EVEN = 3 * PERIOD + 1000
T_BOUNDARY = 4 * PERIOD
PREFIX = "runs/colab/run-1/attempt-1"


def test_active_generation_alternates_by_period():
    assert bucket.active_generation(T_EVEN) == bucket.ROTATION_GENERATIONS[3 % 2]
    assert bucket.active_generation(T_BOUNDARY + 1000) == bucket.ROTATION_GENERATIONS[4 % 2]
    assert bucket.active_generation(T_EVEN) != bucket.active_generation(T_BOUNDARY + 1000)


def test_readable_generations_inside_and_outside_overlap():
    inside = bucket.readable_generations(T_BOUNDARY + OVERLAP - 1)
    assert len(inside) == 2
    assert inside[0] == bucket.active_generation(T_BOUNDARY + OVERLAP - 1)
    outside = bucket.readable_generations(T_BOUNDARY + OVERLAP + 1)
    assert outside == (bucket.active_generation(T_BOUNDARY + OVERLAP + 1),)


def test_wipe_due_only_after_the_overlap():
    assert bucket.wipe_due_generation(T_BOUNDARY + OVERLAP - 1) is None
    due = bucket.wipe_due_generation(T_BOUNDARY + OVERLAP + 1)
    assert due is not None
    assert due not in bucket.readable_generations(T_BOUNDARY + OVERLAP + 1)


class _Clock:
    def __init__(self, at):
        self.at = at

    def __call__(self):
        return self.at


class _FakeTransport(HfBucketBackend):
    """The backend with its CLI legs replaced by an
    in-memory store keyed by bucket id then object path."""

    def __init__(self, clock):
        super().__init__("venue-runs", now_fn=clock)
        self.store = {}

    def _bucket_of(self, addr):
        return addr.split("/")[3]

    def _path_of(self, addr):
        return "/".join(addr.split("/")[4:])

    def _run(self, args, input_bytes=None):
        op = args[1]
        if op == "sync":
            stage, addr = Path(args[2]), args[3]
            bucket_id, prefix = self._bucket_of(addr), self._path_of(addr)
            for item in sorted(stage.rglob("*")):
                if item.is_file():
                    rel = item.relative_to(stage).as_posix()
                    self.store.setdefault(bucket_id, {})[f"{prefix}/{rel}"] = item.read_bytes()
            return subprocess.CompletedProcess(args, 0, b"", b"")
        if op == "cp" and input_bytes is not None:
            addr = args[3]
            self.store.setdefault(self._bucket_of(addr), {})[self._path_of(addr)] = input_bytes
            return subprocess.CompletedProcess(args, 0, b"", b"")
        if op == "list":
            addr = args[2]
            lines = [p for p in self.store.get(self._bucket_of(addr), {}) if p.startswith("runs/")]
            return subprocess.CompletedProcess(args, 0, ("\n".join(sorted(lines))).encode(), b"")
        if op == "remove":
            addr = args[2]
            bucket_id, prefix = self._bucket_of(addr), self._path_of(addr)
            objects = self.store.get(bucket_id, {})
            for path in [p for p in objects if p == prefix or p.startswith(prefix + "/")]:
                del objects[path]
            return subprocess.CompletedProcess(args, 0, b"", b"")
        raise AssertionError(f"unexpected hf call {args}")

    def _download(self, prefix, name, bucket_id):
        return self.store.get(bucket_id, {}).get(f"{prefix}/{name}")


def test_write_read_across_the_rotation_with_overlap():
    clock = _Clock(T_EVEN)
    backend = _FakeTransport(clock)
    backend.put_outputs(PREFIX, [("out.txt", b"payload")])
    active = bucket.rotated_bucket_id("venue-runs", bucket.active_generation(T_EVEN))
    assert f"{PREFIX}/out.txt" in backend.store[active]
    assert backend.read_output(PREFIX, "out.txt") == b"payload"
    # Rotate: inside the overlap the retired generation
    # still resolves, and new writes land in the new one.
    clock.at = T_BOUNDARY + 60
    assert backend.read_output(PREFIX, "out.txt") == b"payload"
    backend.put_outputs(PREFIX, [("new.txt", b"fresh")])
    new_active = bucket.rotated_bucket_id("venue-runs", bucket.active_generation(clock.at))
    assert new_active != active
    assert f"{PREFIX}/new.txt" in backend.store[new_active]
    # Past the overlap the retired generation stands
    # wiped, and its objects no longer resolve.
    clock.at = T_BOUNDARY + OVERLAP + 60
    assert backend.read_output(PREFIX, "new.txt") == b"fresh"
    backend.list_runs()
    assert backend.store.get(active, {}) == {}
    assert backend.read_output(PREFIX, "out.txt") is None


def test_marker_create_only_across_generations():
    clock = _Clock(T_EVEN)
    backend = _FakeTransport(clock)
    marker = bucket.build_marker("complete", 0, "2027-01-01T00:00:00Z")
    backend.stamp_marker(PREFIX, marker)
    clock.at = T_BOUNDARY + 60
    assert backend.read_marker(PREFIX) == marker


def test_rendezvous_env_plants_the_runs_face():
    class _Backend:
        def active_bucket_id(self):
            return "bucket-active-00"

    rec = {"run_id": "run-00", "caller": "fictional-caller", "attempt": 2,
           "outputs": ["verdict.txt", "log.txt"],
           "results": {"route": "bucket", "bucket": "bucket-base",
                       "prefix": "runs/colab/run-00/attempt-2"}}
    env = bucket.rendezvous_env(rec, _Backend(), "token-00")
    assert env["BUCKET_ID"] == "bucket-active-00"
    assert env["BUCKET_PREFIX"] == "runs/colab/run-00/attempt-2"
    assert env["BUCKET_OUTPUTS"] == "verdict.txt,log.txt"
    assert env["BUCKET_ATTEMPT"] == "2"
    assert env["HF_TOKEN"] == "token-00"


def test_the_stamp_trailer_runs_the_rendezvous_before_the_exit_code():
    from runner.reap import build_launch_stamp

    plain = build_launch_stamp("job.py", "out", "", "run-00")
    assert "_rendezvous" not in plain
    stamped = build_launch_stamp(
        "job.py", "out", "", "run-00",
        rendezvous={"run_id": "run-00", "source": "print('stage')"})
    assert "bucket_rendezvous.py" in stamped
    assert stamped.index("_rendezvous(") < stamped.index(".exit-code")
