"""Payload-leg partition validation (payloadcheck): the
verdict matrix and the job-face exemptions.

Pins: a file at or under the cap is PARTITIONED, over it
SINGULAR; a directory leg is PARTITIONED only when every
part measures at or under the cap; a singular leg refuses
at dispatch unless the job's face carries a transfer or
data-manifest route, or a partition whose per-part size
is at or under the cap — a partition naming parts over
the cap is singular in disguise and still refuses; a
missing upload path is not this leg's refusal.
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

pc = load_module("payloadcheck", REPO / "sync" / "runner" / "payloadcheck.py")
SMALL = 1024
OVER = pc.CAP + 1


def _file(base, name, size):
    p = Path(base) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "wb") as fh:
        fh.write(b"\0" * size)
    return p


def test_file_under_cap_is_partitioned(tmp_path):
    f = _file(tmp_path, "small.bin", SMALL)
    verdict, _ = pc.leg_verdict(f)
    assert verdict == "PARTITIONED"


def test_file_over_cap_is_singular(tmp_path):
    f = _file(tmp_path, "big.bin", OVER)
    verdict, why = pc.leg_verdict(f)
    assert verdict == "SINGULAR" and "over" in why


def test_directory_leg_partitioned_only_when_every_part_fits(tmp_path):
    d = tmp_path / "parts"
    _file(d, "a.part", SMALL)
    _file(d, "b.part", pc.CAP)
    verdict, _ = pc.leg_verdict(d)
    assert verdict == "PARTITIONED"
    _file(d, "c.part", OVER)
    verdict, why = pc.leg_verdict(d)
    assert verdict == "SINGULAR" and "1 over" in why


def test_singular_leg_without_a_face_refuses(tmp_path):
    _file(tmp_path, "big.bin", OVER)
    job = {"uploads": ["big.bin"]}
    refusal = pc.refusal_for_uploads(job, tmp_path)
    assert refusal is not None and "singular" in refusal and "big.bin" in refusal


def test_transfer_and_data_manifest_routes_exempt(tmp_path):
    _file(tmp_path, "big.bin", OVER)
    for route in ("transfer", "data-manifest"):
        job = {"uploads": ["big.bin"], "payload": {"route": route}}
        assert pc.refusal_for_uploads(job, tmp_path) is None


def test_partition_face_must_price_parts_under_the_cap(tmp_path):
    _file(tmp_path, "big.bin", OVER)
    good = {"uploads": ["big.bin"],
            "payload": {"partition": {"parts": 40, "part_bytes": 32 * 1024 * 1024, "resume": "per-part"}}}
    assert pc.refusal_for_uploads(good, tmp_path) is None
    disguised = {"uploads": ["big.bin"],
                 "payload": {"partition": {"parts": 2, "part_bytes": OVER, "resume": "per-part"}}}
    assert pc.refusal_for_uploads(disguised, tmp_path) is not None


def test_small_legs_and_missing_paths_do_not_refuse(tmp_path):
    _file(tmp_path, "small.bin", SMALL)
    job = {"uploads": ["small.bin", "absent.bin"]}
    assert pc.refusal_for_uploads(job, tmp_path) is None
