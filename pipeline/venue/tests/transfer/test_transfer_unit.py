"""Chunked transfer unit tests against a fake colab CLI (no network).

The fake keeps a dict as the VM's /content and dispatches exec calls
on the transfer snippets' marker comments. Pins the
reliability contract: a part that fails is retried, a part already on
the far side with a matching SHA-256 is not moved again (resume), a
same-size corrupt part is detected by hash and re-moved, and a
transfer that exhausts its attempts reports the failed stage so a
later re-run resumes instead of restarting.

The bin/colab-xfer section loads the verb against the same fake and
pins the E7 contract: the move lands in parts, the transfer record
at results/xfers/<id>.json tracks part progress as it happens and
the terminal state at the end, and a failed move re-invoked with
the same id resumes from the verified parts.
"""

import hashlib
import importlib.util
import json
import re
import subprocess
from datetime import datetime, timezone
from importlib.machinery import SourceFileLoader
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
spec = importlib.util.spec_from_file_location("transfer", REPO / "sync" / "transfer.py")
xfer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(xfer)

CONTENT = bytes(range(200))  # 4 parts at the test chunk size of 64


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class FakeColab:
    def __init__(self):
        self.remote = {}          # /content: name -> bytes
        self.fail_uploads = {}    # part name -> failures left to inject
        self.fail_downloads = {}
        self.corrupt_downloads = {}  # part name -> corrupt deliveries left
        self.hang_uploads = {}    # part name -> wedges left (raise TimeoutExpired)
        self.upload_timeouts = []  # the timeout kwarg of every upload call
        self.ping_calls = 0
        self.ping_dead = False    # the wedge probe finds the channel dead
        self.upload_calls = []
        self.download_calls = []

    def __call__(self, *args, timeout=3600):
        op = args[0]
        if op == "upload":
            local, remotepath = Path(args[3]), args[4]
            key = remotepath.removeprefix("/content/")
            name = key.split("/")[-1]
            self.upload_calls.append(name)
            self.upload_timeouts.append(timeout)
            if self.hang_uploads.get(name, 0) > 0:
                self.hang_uploads[name] -= 1
                raise subprocess.TimeoutExpired(args, timeout)
            if self.fail_uploads.get(name, 0) > 0:
                self.fail_uploads[name] -= 1
                return subprocess.CompletedProcess(args, 1, "", "injected upload failure")
            self.remote[key] = local.read_bytes()
            return subprocess.CompletedProcess(args, 0, "", "")
        if op == "download":
            remotepath, local = args[3], Path(args[4])
            key = remotepath.removeprefix("/content/")
            name = key.split("/")[-1]
            self.download_calls.append(name)
            if self.fail_downloads.get(name, 0) > 0:
                self.fail_downloads[name] -= 1
                return subprocess.CompletedProcess(args, 1, "", "injected download failure")
            data = self.remote[key]
            if self.corrupt_downloads.get(name, 0) > 0:
                self.corrupt_downloads[name] -= 1
                data = bytes([data[0] ^ 0xFF]) + data[1:]
            local.write_bytes(data)
            return subprocess.CompletedProcess(args, 0, "", "")
        if op == "exec":
            code = Path(args[args.index("-f") + 1]).read_text()
            return self._exec(code)
        raise AssertionError(f"unexpected colab op {op}")

    def _exec(self, code):
        def ok(payload):
            return subprocess.CompletedProcess([], 0, json.dumps(payload), "")

        if "# transfer:ping" in code:
            self.ping_calls += 1
            if self.ping_dead:
                return subprocess.CompletedProcess([], 1, "", "channel dead")
            return ok({})
        if "# transfer:part-hashes" in code:
            names = json.loads(re.search(r"NAMES = (\[.*\])", code).group(1))
            return ok({n: sha(self.remote[n]) for n in names if n in self.remote})
        if "# transfer:reassemble" in code:
            parts = json.loads(re.search(r"parts = (\[.*\])", code).group(1))
            out_name = re.search(r"open\(os\.path\.join\(BASE, '([^']+)'\), 'wb'\)", code).group(1)
            blob = b"".join(self.remote[p] for p in parts)
            self.remote[out_name] = blob
            return ok({"sha256": sha(blob)})
        if "# transfer:split" in code:
            remote = json.loads(re.search(r'REMOTE = (".*?")', code).group(1))
            blob = self.remote[remote]
            # Mirror the snippet's staging derivation: inside
            # the remote file's directory when it carries one,
            # the session-root form for a bare name.
            parent = remote.rsplit("/", 1)[0] if "/" in remote else ""
            staging = f"{parent}/.xfer-{sha(blob)[:12]}" if parent else f".xfer-{sha(blob)[:12]}"
            parts = []
            ch = int(re.search(r"CH = (\d+)", code).group(1))
            for i in range(0, len(blob), ch):
                c = blob[i:i + ch]
                name = f"{staging}/{remote}.dl-{len(parts):03d}"
                self.remote[name] = c
                parts.append({"name": name, "size": len(c), "sha256": sha(c)})
            return ok({"size": len(blob), "sha256": sha(blob), "dir": staging, "parts": parts})
        if "# transfer:cleanup" in code:
            target = json.loads(re.search(r'TARGET = (".*?")', code).group(1))
            staging = json.loads(re.search(r'DIR = (".*?")', code).group(1))
            for key in list(self.remote):
                if key.startswith(staging + "/") or key.startswith((target + ".part-", target + ".dl-")):
                    del self.remote[key]
            return ok({})
        raise AssertionError("unmarked exec snippet")


def harness(tmp_path, monkeypatch):
    fake = FakeColab()
    monkeypatch.setattr(xfer, "REPO", tmp_path)
    monkeypatch.setattr(xfer, "CHUNK", 64)
    monkeypatch.setattr(xfer, "PART_BACKOFF_S", 0)
    monkeypatch.setattr(xfer, "colab", fake)
    local = tmp_path / "big.bin"
    local.write_bytes(CONTENT)
    return fake, local


def test_upload_clean_multipart(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    r = xfer.chunked_upload("s", local, "big.bin")
    assert r["ok"] and r["parts"] == 4
    assert r["uploaded_parts"] == 4 and r["resumed_parts"] == 0
    assert fake.remote["big.bin"] == CONTENT


def test_upload_into_a_run_directory_lands_whole(tmp_path, monkeypatch):
    # The runner's per-run form (Step 5): the remote name
    # carries a directory — parts stage nested under the
    # staging dir, the reassembled target lands inside the
    # run directory, and no part residue remains anywhere.
    fake, local = harness(tmp_path, monkeypatch)
    r = xfer.chunked_upload("s", local, "runs/run-9/big.bin")
    assert r["ok"] and r["parts"] == 4
    assert fake.remote == {"runs/run-9/big.bin": CONTENT}


def test_upload_into_a_run_directory_stages_its_parts_there(tmp_path, monkeypatch):
    # The staging follows the target (the runner cure): a
    # chunked upload into a per-run directory stages its parts
    # inside that directory, under its .xfer-<digest> — never
    # in the session-root staging slot every run moving the
    # same payload would share. An exhausted part leaves the
    # earlier parts as resume state; where they sit is the
    # observable.
    fake, local = harness(tmp_path, monkeypatch)
    fake.fail_uploads["big.bin.part-002"] = xfer.PART_ATTEMPTS
    r = xfer.chunked_upload("s", local, "runs/run-9/big.bin")
    assert not r["ok"] and r["stage"] == "upload part 2"
    staged = sorted(fake.remote)
    assert len(staged) == 2 and all(k.startswith("runs/run-9/.xfer-") for k in staged), staged
    assert not any(k.startswith(".xfer-") for k in fake.remote)


def test_two_runs_chunking_the_same_payload_stage_apart(tmp_path, monkeypatch):
    # The segfin packet shape: several runs on one session
    # stage the identical payload (one tree tar) under the
    # same basename for different targets. Their staging is
    # disjoint by target directory, so the first run's
    # completion cleanup cannot delete the second run's
    # in-flight parts, the second run resumes from its own
    # staged parts, and each run's assembled file is its own.
    fake, local = harness(tmp_path, monkeypatch)
    fake.fail_uploads["big.bin.part-002"] = xfer.PART_ATTEMPTS
    r = xfer.chunked_upload("s", local, "runs/run-10/big.bin")
    assert not r["ok"]
    fake.fail_uploads.clear()
    r9 = xfer.chunked_upload("s", local, "runs/run-9/big.bin")
    assert r9["ok"] and fake.remote["runs/run-9/big.bin"] == CONTENT
    staged10 = sorted(k for k in fake.remote if k.startswith("runs/run-10/"))
    assert len(staged10) == 2 and all(".xfer-" in k for k in staged10), staged10
    r10 = xfer.chunked_upload("s", local, "runs/run-10/big.bin")
    assert r10["ok"] and r10["resumed_parts"] == 2
    assert fake.remote["runs/run-10/big.bin"] == CONTENT
    assert set(fake.remote) == {"runs/run-9/big.bin", "runs/run-10/big.bin"}


def test_two_runs_chunking_the_same_basename_land_disjoint(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    other = tmp_path / "other.bin"
    other_content = bytes(reversed(range(200)))
    other.write_bytes(other_content)
    assert xfer.chunked_upload("s", local, "runs/run-9/big.bin")["ok"]
    assert xfer.chunked_upload("s", other, "runs/run-10/big.bin")["ok"]
    assert fake.remote == {"runs/run-9/big.bin": CONTENT, "runs/run-10/big.bin": other_content}


def test_upload_retries_a_dropped_part(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    fake.fail_uploads["big.bin.part-001"] = 2  # attempts 1-2 drop, 3rd lands
    r = xfer.chunked_upload("s", local, "big.bin")
    assert r["ok"] and r["retried_parts"] == 1
    assert fake.remote["big.bin"] == CONTENT


def test_upload_wedged_part_dead_channel_stalls_bounded(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    fake.hang_uploads["big.bin.part-001"] = 99  # the part wedges every attempt
    fake.ping_dead = True                       # and the channel stays dead
    r = xfer.chunked_upload("s", local, "big.bin", budget_s=30)
    # The stall is named at the wedged part after ONE attempt:
    # the dead ping refuses the retry instead of stacking
    # another unbounded attempt on the channel.
    assert not r["ok"] and r["channel_stall"] and r["stage"] == "channel stall (upload part 1)"
    assert fake.upload_calls.count("big.bin.part-001") == 1
    assert fake.ping_calls == 1
    # Every attempt's subprocess bound is the budget's
    # remaining seconds, never the 3600 s backstop: a 600 s
    # budget can no longer read 1559 s elapsed.
    assert fake.upload_timeouts and all(t <= 30 for t in fake.upload_timeouts)


def test_upload_wedged_part_recovers_when_the_channel_answers(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    fake.hang_uploads["big.bin.part-001"] = 1  # one wedge, then the channel clears
    r = xfer.chunked_upload("s", local, "big.bin", budget_s=120)
    assert r["ok"] and r["retried_parts"] == 1
    assert fake.ping_calls == 1
    assert fake.remote["big.bin"] == CONTENT


def test_upload_fast_failure_never_probes_the_channel(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    fake.fail_uploads["big.bin.part-002"] = 1  # a fast refusal: channel-responsive by evidence
    r = xfer.chunked_upload("s", local, "big.bin", budget_s=120)
    assert r["ok"]
    assert fake.ping_calls == 0


def test_upload_exhaustion_reports_stage_then_rerun_resumes(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    fake.fail_uploads["big.bin.part-002"] = 99
    r = xfer.chunked_upload("s", local, "big.bin")
    assert not r["ok"] and r["stage"] == "upload part 2" and r["attempts"] == xfer.PART_ATTEMPTS
    fake.fail_uploads.clear()
    calls_before = len(fake.upload_calls)
    r2 = xfer.chunked_upload("s", local, "big.bin")
    # Parts 0-1 landed before the failure; part 3 was never attempted.
    assert r2["ok"] and r2["resumed_parts"] == 2 and r2["uploaded_parts"] == 2
    assert len(fake.upload_calls) - calls_before == 2  # only the missing parts moved


def test_upload_resume_reuploads_a_corrupt_remote_part(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    staging = xfer._xfer_dir(sha(CONTENT))
    # The residue of an interrupted earlier attempt: all four
    # parts sit in the staging directory, part 1 corrupt (same
    # size, wrong bytes) — plus a legacy flat part from a
    # pre-fix transfer of the same target.
    for i in range(4):
        fake.remote[f"{staging}/big.bin.part-{i:03d}"] = CONTENT[i * 64:(i + 1) * 64]
    good = CONTENT[64:128]
    fake.remote[f"{staging}/big.bin.part-001"] = bytes([good[0] ^ 0xFF]) + good[1:]
    fake.remote["big.bin.part-001"] = fake.remote[f"{staging}/big.bin.part-001"]
    r = xfer.chunked_upload("s", local, "big.bin")
    assert r["ok"] and r["resumed_parts"] == 3 and r["uploaded_parts"] == 1
    assert fake.remote["big.bin"] == CONTENT
    assert set(fake.remote) == {"big.bin"}, "the completed transfer left part residue behind (staging or legacy)"


def test_completed_upload_leaves_no_part_residue_for_a_consumer_glob(tmp_path, monkeypatch):
    """The strip-lane specimen: xfer parts left
    flat beside a bundle were swallowed by the job's part-*
    reassembly glob and doubled it (118 MB -> 236 MB). After
    a completed transfer, the target's directory holds only
    the target: parts live under a per-transfer staging
    directory during the move and are removed on success."""
    fake, local = harness(tmp_path, monkeypatch)
    r = xfer.chunked_upload("s", local, "big.bin")
    assert r["ok"]
    assert set(fake.remote) == {"big.bin"}, fake.remote.keys()
    # The consumer's naive glob over the directory reassembles
    # exactly the payload — there is nothing else to swallow.
    swallowed = b"".join(fake.remote[k] for k in sorted(fake.remote) if "part-" in k or k == "big.bin")
    assert swallowed == CONTENT


def test_completed_download_removes_its_remote_split_parts(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    fake.remote["big.bin"] = CONTENT
    dest = tmp_path / "down" / "big.bin"
    r = xfer.chunked_download("s", "big.bin", dest)
    assert r["ok"]
    assert set(fake.remote) == {"big.bin"}, fake.remote.keys()


def test_download_clean_and_hash_verified(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    fake.remote["big.bin"] = CONTENT
    dest = tmp_path / "down" / "big.bin"
    r = xfer.chunked_download("s", "big.bin", dest)
    assert r["ok"] and r["bytes"] == len(CONTENT) and r["sha256"] == sha(CONTENT)
    assert dest.read_bytes() == CONTENT


def test_download_retries_and_rejects_corrupt_delivery(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    fake.remote["big.bin"] = CONTENT
    fake.fail_downloads["big.bin.dl-000"] = 1
    fake.corrupt_downloads["big.bin.dl-002"] = 1  # rc 0 but wrong bytes once
    dest = tmp_path / "down" / "big.bin"
    r = xfer.chunked_download("s", "big.bin", dest)
    assert r["ok"] and r["retried_parts"] == 2
    assert dest.read_bytes() == CONTENT


def test_download_resume_skips_verified_local_parts(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    fake.remote["big.bin"] = CONTENT
    dest = tmp_path / "down" / "big.bin"
    assert xfer.chunked_download("s", "big.bin", dest)["ok"]
    calls_before = len(fake.download_calls)
    r = xfer.chunked_download("s", "big.bin", dest)
    assert r["ok"] and r["resumed_parts"] == 4 and r["downloaded_parts"] == 0
    assert len(fake.download_calls) == calls_before


def test_download_exhaustion_reports_stage_then_rerun_resumes(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    fake.remote["big.bin"] = CONTENT
    fake.fail_downloads["big.bin.dl-002"] = 99  # part 2 never lands
    dest = tmp_path / "down" / "big.bin"
    r = xfer.chunked_download("s", "big.bin", dest)
    assert not r["ok"] and r["stage"].endswith("/big.bin.dl-002") and r["attempts"] == xfer.PART_ATTEMPTS
    fake.fail_downloads.clear()
    calls_before = len(fake.download_calls)
    r2 = xfer.chunked_download("s", "big.bin", dest)
    # Parts 0-1 landed verified before the failure; part 3 was never attempted.
    assert r2["ok"] and r2["resumed_parts"] == 2 and r2["downloaded_parts"] == 2
    assert len(fake.download_calls) - calls_before == 2  # only the missing parts moved
    assert dest.read_bytes() == CONTENT


def test_download_from_a_run_directory_stages_apart(tmp_path, monkeypatch):
    # The receiving side mirrors the upload side: the remote
    # split of a file inside a per-run directory stages its
    # parts inside that directory, and the local parts stage
    # under var/chunks at the source-relative path — never
    # the flat per-basename slot two runs pulling same-named
    # outputs would share. A part that never lands leaves
    # both stagings as the observable resume state, and the
    # re-run resumes from them.
    fake, local = harness(tmp_path, monkeypatch)
    fake.remote["run-out-9/gate.log"] = CONTENT
    fake.fail_downloads["gate.log.dl-002"] = xfer.PART_ATTEMPTS
    dest = tmp_path / "down" / "gate.log"
    r = xfer.chunked_download("s", "run-out-9/gate.log", dest)
    assert not r["ok"]
    staged = sorted(k for k in fake.remote if k != "run-out-9/gate.log")
    assert len(staged) == 4 and all(k.startswith("run-out-9/.xfer-") for k in staged), staged
    local_parts = sorted(p.name for p in (tmp_path / "var" / "chunks" / "run-out-9").glob("*"))
    assert local_parts == ["gate.log.dl-000", "gate.log.dl-001"]
    assert not (tmp_path / "var" / "chunks" / "gate.log.dl-000").exists()
    fake.fail_downloads.clear()
    r2 = xfer.chunked_download("s", "run-out-9/gate.log", dest)
    assert r2["ok"] and r2["resumed_parts"] == 2 and dest.read_bytes() == CONTENT
    assert set(fake.remote) == {"run-out-9/gate.log"}


# --- bin/colab-xfer: the verb over the library ------------------------------

vspec = importlib.util.spec_from_loader(
    "colab_xfer", SourceFileLoader("colab_xfer", str(REPO / "bin" / "colab-xfer")))
verb = importlib.util.module_from_spec(vspec)
vspec.loader.exec_module(verb)


def verb_harness(tmp_path, monkeypatch):
    """The verb's own transfer module wired to the fake world, its
    records rooted in tmp, and no ambient caller claim — the claim
    the environment happens to carry is not the verb's to inherit
    in a test."""
    fake = FakeColab()
    t = verb.transfer
    monkeypatch.setattr(t, "REPO", tmp_path)
    monkeypatch.setattr(t, "CHUNK", 64)
    monkeypatch.setattr(t, "PART_BACKOFF_S", 0)
    monkeypatch.setattr(t, "colab", fake)
    monkeypatch.setattr(verb, "XFERS", tmp_path / "xfers")
    monkeypatch.delenv("VENUE_CALLER", raising=False)
    local = tmp_path / "big.bin"
    local.write_bytes(CONTENT)
    return fake, local


def read_xfer_record(tmp_path, xfer_id):
    return json.loads((tmp_path / "xfers" / f"{xfer_id}.json").read_text())


def _plant_journal(tmp_path, ok):
    journal = tmp_path / "var" / "launch-health.jsonl"
    journal.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    journal.write_text(json.dumps({"ts": now, "session": "s", "stage": "upload", "ok": ok, "detail": ""}) + "\n")


def test_upload_skips_the_probe_on_a_degraded_session(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    staging = xfer._xfer_dir(sha(CONTENT))
    # Perfect resume state sits on the VM — but the session's
    # launch journal reads degraded (the specimen: the
    # verify leg is the failing leg on a bad channel), so the
    # probe is skipped and every part uploads anyway.
    for i in range(4):
        fake.remote[f"{staging}/big.bin.part-{i:03d}"] = CONTENT[i * 64:(i + 1) * 64]
    _plant_journal(tmp_path, ok=False)
    probes = []
    real_exec = fake._exec
    monkeypatch.setattr(fake, "_exec", lambda code: (probes.append(code), real_exec(code))[1])
    r = xfer.chunked_upload("s", local, "big.bin")
    assert r["ok"] and r["probe_skipped"] is True
    assert r["resumed_parts"] == 0 and r["uploaded_parts"] == 4
    assert not any("part-hashes" in code for code in probes), "the probe ran on a degraded session"
    assert fake.remote["big.bin"] == CONTENT


def test_upload_probes_a_healthy_session(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    _plant_journal(tmp_path, ok=True)
    r = xfer.chunked_upload("s", local, "big.bin")
    assert r["ok"] and r["probe_skipped"] is False


def test_xfer_up_completes_in_parts_and_records_terminal_state(tmp_path, monkeypatch, capsys):
    fake, local = verb_harness(tmp_path, monkeypatch)
    rc = verb.main(["up", "-s", "s", str(local), "/content/big.bin", "--id", "up-1"])
    assert rc == 0
    printed = json.loads(capsys.readouterr().out)
    rec = read_xfer_record(tmp_path, "up-1")
    assert printed == rec  # what the caller sees is the stored record
    assert rec["state"] == "complete" and rec["direction"] == "up"
    assert rec["remote_name"] == "big.bin"  # the /content/ prefix was stripped
    assert rec["parts"] == 4 and rec["parts_done"] == 4
    assert rec["resumed_parts"] == 0 and rec["moved_parts"] == 4
    assert rec["sha256"] == sha(CONTENT) and rec["remote_sha256"] == sha(CONTENT)
    assert rec["bytes"] == len(CONTENT) and rec["bytes"] > verb.transfer.CHUNK
    assert rec["started_at"] and rec["finished_at"] and rec["error"] is None
    assert rec["caller"] is None
    assert fake.remote["big.bin"] == CONTENT


def test_xfer_record_tracks_part_progress_as_it_happens(tmp_path, monkeypatch, capsys):
    fake, local = verb_harness(tmp_path, monkeypatch)
    record_path = tmp_path / "xfers" / "up-2.json"
    seen = []
    real_colab = verb.transfer.colab

    def spying_colab(*a, **kw):
        if a and a[0] == "upload" and record_path.exists():
            seen.append(json.loads(record_path.read_text())["parts_done"])
        return real_colab(*a, **kw)

    monkeypatch.setattr(verb.transfer, "colab", spying_colab)
    rc = verb.main(["up", "-s", "s", str(local), "big.bin", "--id", "up-2"])
    capsys.readouterr()
    assert rc == 0
    # Each upload after the first could already read a record whose
    # parts_done counted the parts landed before it.
    assert seen == [0, 1, 2, 3]


def test_xfer_up_exhaustion_records_the_failed_stage(tmp_path, monkeypatch, capsys):
    fake, local = verb_harness(tmp_path, monkeypatch)
    fake.fail_uploads["big.bin.part-001"] = 99
    rc = verb.main(["up", "-s", "s", str(local), "big.bin", "--id", "up-3"])
    capsys.readouterr()
    assert rc == 1
    rec = read_xfer_record(tmp_path, "up-3")
    assert rec["state"] == "failed" and rec["error"]["stage"] == "upload part 1"
    assert rec["parts_done"] == 1 and rec["moved_parts"] == 1
    assert rec["finished_at"]


def test_xfer_down_killed_part_then_rerun_resumes_verified_parts(tmp_path, monkeypatch, capsys):
    fake, local = verb_harness(tmp_path, monkeypatch)
    fake.remote["big.bin"] = CONTENT
    fake.fail_downloads["big.bin.dl-002"] = 99  # the run dies on part 2
    dest = tmp_path / "down" / "big.bin"
    rc = verb.main(["down", "-s", "s", "big.bin", str(dest), "--id", "down-1"])
    capsys.readouterr()
    assert rc == 1
    rec = read_xfer_record(tmp_path, "down-1")
    assert rec["state"] == "failed" and rec["error"]["stage"].endswith("/big.bin.dl-002")
    assert rec["parts_done"] == 2  # parts 0-1 landed verified before the failure
    fake.fail_downloads.clear()
    calls_before = len(fake.download_calls)
    rc = verb.main(["down", "-s", "s", "big.bin", str(dest), "--id", "down-1"])
    capsys.readouterr()
    assert rc == 0
    assert len(fake.download_calls) - calls_before == 2  # only parts 2-3 re-moved
    rec = read_xfer_record(tmp_path, "down-1")
    assert rec["state"] == "complete" and rec["error"] is None
    assert rec["resumed_parts"] == 2 and rec["moved_parts"] == 2
    assert dest.read_bytes() == CONTENT


def test_xfer_status_reads_the_record_and_needs_no_session(tmp_path, monkeypatch, capsys):
    fake, local = verb_harness(tmp_path, monkeypatch)
    assert verb.main(["up", "-s", "s", str(local), "big.bin", "--id", "up-4"]) == 0
    capsys.readouterr()
    assert verb.main(["status", "up-4"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["xfer_id"] == "up-4" and out["state"] == "complete"
    assert verb.main(["status", "no-such-id"]) == 2


def test_xfer_status_exit_code_carries_the_record_state(tmp_path, monkeypatch, capsys):
    fake, local = verb_harness(tmp_path, monkeypatch)
    xfers = tmp_path / "xfers"
    xfers.mkdir(parents=True, exist_ok=True)
    for xfer_id, state in (("st-failed", "failed"), ("st-running", "running"), ("st-starting", "starting")):
        (xfers / f"{xfer_id}.json").write_text(json.dumps({"xfer_id": xfer_id, "state": state}))
    # A poller keying on the exit code alone must never read a
    # failed or still-running move as a success.
    assert verb.main(["status", "st-failed"]) == 1
    capsys.readouterr()
    assert verb.main(["status", "st-running"]) == 3
    capsys.readouterr()
    assert verb.main(["status", "st-starting"]) == 3
    capsys.readouterr()


def test_xfer_move_prints_a_one_line_verdict_to_stderr(tmp_path, monkeypatch, capsys):
    fake, local = verb_harness(tmp_path, monkeypatch)
    assert verb.main(["up", "-s", "s", str(local), "big.bin", "--id", "up-verdict"]) == 0
    err = capsys.readouterr().err
    assert f"up complete big.bin sha256 {sha(CONTENT)}" in err
    fake.fail_uploads["big.bin.part-001"] = 99
    assert verb.main(["up", "-s", "s", str(local), "big.bin", "--id", "up-verdict-fail"]) == 1
    err = capsys.readouterr().err
    assert "up FAILED big.bin" in err and "upload part 1" in err


def test_xfer_refuses_a_remote_path_that_is_not_a_bare_name(tmp_path, monkeypatch, capsys):
    fake, local = verb_harness(tmp_path, monkeypatch)
    rc = verb.main(["up", "-s", "s", str(local), "sub/dir.bin", "--id", "up-5"])
    capsys.readouterr()
    assert rc == 2
    assert not (tmp_path / "xfers" / "up-5.json").exists()  # refused before any record
    assert fake.upload_calls == []


def _timeout_on(marker, fake):
    """A colab stand-in that raises TimeoutExpired for exec
    snippets carrying marker and delegates everything else."""

    def call(*args, timeout=3600):
        if args[0] == "exec":
            code = Path(args[args.index("-f") + 1]).read_text()
            if marker in code:
                raise subprocess.TimeoutExpired("colab", timeout)
        return fake(*args, timeout=timeout)

    return call


def test_verify_phase_timeout_names_its_stage(tmp_path, monkeypatch):
    """The reassemble/verify exec rides the attempt discipline:
    a stall there exhausts attempts and reports the phase —
    never an uncaught timeout, never a stage-less failure
    (the xfer verify stalls)."""
    fake, local = harness(tmp_path, monkeypatch)
    monkeypatch.setattr(xfer, "colab", _timeout_on("# transfer:reassemble", fake))
    r = xfer.chunked_upload("s", local, "big.bin")
    assert not r["ok"] and r["stage"] == "verify (reassemble)"


def test_part_hash_probe_timeout_just_uploads_everything(tmp_path, monkeypatch):
    """The resume probe is non-fatal by design: its timeout is
    caught inside the bound and the transfer proceeds with no
    resume information instead of stalling in front of a move
    that has not started."""
    fake, local = harness(tmp_path, monkeypatch)
    monkeypatch.setattr(xfer, "colab", _timeout_on("# transfer:part-hashes", fake))
    r = xfer.chunked_upload("s", local, "big.bin")
    assert r["ok"] and r["resumed_parts"] == 0 and r["uploaded_parts"] == 4
    assert fake.remote["big.bin"] == CONTENT


def test_split_timeout_names_its_stage(tmp_path, monkeypatch):
    fake, local = harness(tmp_path, monkeypatch)
    fake.remote["big.bin"] = CONTENT
    monkeypatch.setattr(xfer, "colab", _timeout_on("# transfer:split", fake))
    r = xfer.chunked_download("s", "big.bin", tmp_path / "out.bin")
    assert not r["ok"] and r["stage"] == "remote split"


def test_upload_parts_are_staged_under_the_transfer_token(tmp_path, monkeypatch):
    """The B3-S3b specimen: local part files named
    by remote_name alone were one flat slot per name, so two
    concurrent transfers of different files under one remote
    name overwrote each other's parts between split and
    upload. Parts now stage under a per-transfer token dir,
    distinct tokens never share a part path, and the staging
    is removed when the transfer closes."""
    fake, local = harness(tmp_path, monkeypatch)
    sources = []
    real_call = fake.__call__

    def recording(*args, **kwargs):
        if args and args[0] == "upload":
            sources.append(Path(args[3]))
        return real_call(*args, **kwargs)

    monkeypatch.setattr(xfer, "colab", recording)
    other = tmp_path / "other.bin"
    other.write_bytes(bytes(range(199, -1, -1)))
    r1 = xfer.chunked_upload("s", local, "big.bin", staging_token="run-a")
    r2 = xfer.chunked_upload("s", other, "big.bin", staging_token="run-b")
    assert r1["ok"] and r2["ok"]
    a_parts = [p for p in sources if "run-a" in p.parts]
    b_parts = [p for p in sources if "run-b" in p.parts]
    assert a_parts and b_parts, sources
    assert not (tmp_path / "var" / "chunks" / "run-a").exists()
    assert not (tmp_path / "var" / "chunks" / "run-b").exists()
    assert fake.remote["big.bin"] == bytes(range(199, -1, -1))


class ProbeCounter:
    """A colab wrapper counting the part-hash probe execs —
    the observable that a whole transfer (probe included)
    ran again, as against a per-part resume."""

    def __init__(self, fake):
        self.fake = fake
        self.probes = 0

    def __call__(self, *args, timeout=3600):
        if args and args[0] == "exec":
            code = Path(args[args.index("-f") + 1]).read_text()
            if "# transfer:part-hashes" in code:
                self.probes += 1
        return self.fake(*args, timeout=timeout)


def test_upload_part0_exhaustion_retries_the_whole_transfer_once(tmp_path, monkeypatch):
    """Step 5's specimen (specimen-union-gate
    T161748Z): part 0 exhausts its attempts with zero parts
    landed — 3 attempts, 0 parts, and the old shape resumed
    nothing because the launch itself was over. The whole
    transfer retries once inside the same call: the probe
    runs again, part 0 lands on the fresh pass, and the
    file assembles whole."""
    fake, local = harness(tmp_path, monkeypatch)
    counter = ProbeCounter(fake)
    monkeypatch.setattr(xfer, "colab", counter)
    fake.fail_uploads["big.bin.part-000"] = xfer.PART_ATTEMPTS
    r = xfer.chunked_upload("s", local, "big.bin")
    assert r["ok"] and r.get("whole_transfer_retry") is True
    assert fake.remote["big.bin"] == CONTENT
    assert counter.probes == 2
    assert fake.upload_calls.count("big.bin.part-000") == xfer.PART_ATTEMPTS + 1


def test_upload_part0_failure_past_the_whole_retry_reports_the_stage(tmp_path, monkeypatch):
    """The whole-transfer retry is bounded at one: part 0
    still failing on the fresh pass reports its stage, the
    result carries the retry marker, and the attempt count
    shows exactly two passes — no third."""
    fake, local = harness(tmp_path, monkeypatch)
    fake.fail_uploads["big.bin.part-000"] = 99
    r = xfer.chunked_upload("s", local, "big.bin")
    assert not r["ok"] and r["stage"] == "upload part 0" and r.get("whole_transfer_retry") is True
    assert fake.upload_calls.count("big.bin.part-000") == 2 * xfer.PART_ATTEMPTS


def test_upload_later_part_failure_never_restarts_the_transfer(tmp_path, monkeypatch):
    """A part-N failure does NOT restart the whole
    transfer: no retry marker, the probe ran once, the
    landed parts stay as resume state, and a re-run moves
    only the missing parts (the per-part resume, unchanged)."""
    fake, local = harness(tmp_path, monkeypatch)
    counter = ProbeCounter(fake)
    monkeypatch.setattr(xfer, "colab", counter)
    fake.fail_uploads["big.bin.part-002"] = xfer.PART_ATTEMPTS
    r = xfer.chunked_upload("s", local, "big.bin")
    assert not r["ok"] and r["stage"] == "upload part 2"
    assert "whole_transfer_retry" not in r
    assert counter.probes == 1
    fake.fail_uploads.clear()
    r2 = xfer.chunked_upload("s", local, "big.bin")
    assert r2["ok"] and r2["resumed_parts"] == 2 and "whole_transfer_retry" not in r2
