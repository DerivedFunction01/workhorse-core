import importlib.util
"""The clone-don't-transfer form (owner direction):
a payload/input leg routes to a session-side
clone wherever the payload exists on origin, in
preference to a CLI chunk upload from this
machine.

The pins, by leg:

- the job face: the payload declaration's shapes — an
  object keyed by upload basename, origin {repo, branch,
  path}, every field a non-empty
  string; a key naming no declared leg refuses; a local
  manifest's declaration refuses named (the form is the
  Colab form); the parse never raises and drops incomplete
  entries. The object's `route` / `partition` keys are
  payloadcheck's routing face, reserved by this validator:
  an over-cap leg declaring its transfer routing validates
  through both validators, and the same leg undeclared
  still refuses SINGULAR.
- the fire-time verdict: an origin leg's registry key
  resolves or the fire refuses in seconds.
- presence: a clone-declared leg is present at its
  source — the preflight presence pass does not demand
  the file on this machine; an undeclared leg's absence
  still refuses.
- the launch leg's source selection: a declared leg rides
  the clone drive (and lands in the run's upload
  directory, bytes and cloned head read back); an
  undeclared leg rides the transfer — the selection the
  window makes is parse membership, pinned here.
- the record face: payload_leg_face names the form and
  the source a leg rode, transfer_leg_face names the
  transfer plainly.
- the probe: a declared leg reads CLONE with its source
  named; an undeclared leg the clone census shows on
  origin reads CONVERTIBLE with the origin named; a leg
  in neither reads its size verdict.

The runner modules load against a stub foundation rooted
in a tmp dir, test_results_branch's loader shape; the
stub funnel execs the drive's on-session sources in a
fake content dir, exactly as the fake CLI's working-dir
convention addresses them; git acts run against local
repos in tmp dirs.
"""

import json
import os
import subprocess as sp
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

PROBE = REPO / "var" / "payload-check.py"

ORIGIN_SOURCE = {
    "kind": "origin", "repo": "origin-repo",
    "branch": "main", "path": "data/payload.bin",
}


def _job(**over):
    job = {
        "venue": "colab",
        "uploads": [
            "adapters/colab/jobs/specimen/payload.bin",
            "adapters/colab/jobs/specimen/part01.parquet",
            "adapters/colab/jobs/specimen/plain.txt",
        ],
    }
    job.update(over)
    return job


def _json_from_output(out):
    for line in reversed((out or "").splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("no JSON object in output")


def load_pkg(tmp: Path, *, entries=None, content=None, env_extra=None):
    """payload_clone under one stub package rooted at tmp:
    foundation (REPO in tmp with its var drivers, a funnel
    stub execing drivers in the fake content dir, a lease
    stub recording outcomes, a registry stub over
    `entries`), and a launch stub carrying the run-dir
    name and a healthy plant verdict."""
    package = types.ModuleType("runner_payload_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_payload_unit"] = package
    (tmp / "var").mkdir(parents=True, exist_ok=True)
    content = content or (tmp / "content")
    content.mkdir(parents=True, exist_ok=True)

    def colab(*args, **kw):
        driver = Path(args[args.index("-f") + 1])
        env = dict(os.environ)
        if env_extra:
            env.update(env_extra)
        r = sp.run([sys.executable, str(driver)], cwd=str(content),
                   capture_output=True, text=True, env=env)
        return types.SimpleNamespace(stdout=r.stdout, returncode=r.returncode)

    def get_entry(registry, key):
        if key not in (entries or {}):
            raise ValueError(f"repo {key!r} is not in the registry")
        return key, entries[key]

    foundation = types.ModuleType("runner_payload_unit.foundation")
    foundation.REPO = tmp
    foundation.colab = colab
    foundation.json_object_from_output = _json_from_output
    foundation.lease = types.SimpleNamespace(
        append_launch_outcome=lambda *a, **kw: None)
    foundation.repo_registry = types.SimpleNamespace(
        load_local_registry=lambda repo: {"repos": entries or {}},
        get_entry=get_entry,
    )
    sys.modules["runner_payload_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    launch = types.ModuleType("runner_payload_unit.launch")
    launch.run_upload_dir = lambda run_id: f"runs/{run_id}"
    launch.verify_git_plant = lambda session, run_id, heartbeat=None: None
    sys.modules["runner_payload_unit.launch"] = launch
    clone = load_module(
        "runner_payload_unit.payload_clone",
        REPO / "sync" / "runner" / "payload_clone.py", register=True)
    shape = load_module(
        "payload_shape_unit",
        REPO / "sync" / "runner" / "manifest_shape.py", register=True)
    return {"payload_clone": clone, "manifest_shape": shape,
            "content": content}


def _git(cwd, *args):
    r = sp.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stderr)
    return r.stdout.strip()


# --- The job face -------------------------------------------------------


def test_declaration_shapes_and_parse(tmp_path):
    """Origin declarations parse to their source
    dicts keyed by basename; the parse drops an incomplete
    entry without raising (payload_error names it)."""
    clone = load_pkg(tmp_path)["payload_clone"]
    job = _job(payload={"payload.bin": ORIGIN_SOURCE,
                        "part01.parquet": {
                            "kind": "origin", "repo": "origin-repo",
                            "branch": "main",
                            "path": "shards/part01.parquet"}})
    assert clone.payload_error(job) is None
    sources = clone.parse_payload_sources(job)
    assert sources == {"payload.bin": ORIGIN_SOURCE,
                       "part01.parquet": {
                           "kind": "origin", "repo": "origin-repo",
                           "branch": "main",
                           "path": "shards/part01.parquet"}}
    broken = _job(payload={"payload.bin": {"kind": "origin",
                                           "repo": "origin-repo"}})
    assert clone.parse_payload_sources(broken) == {}
    assert clone.payload_error(_job()) is None
    assert clone.parse_payload_sources(_job()) == {}


def test_payload_error_verdicts(tmp_path):
    """Every malformed declaration shape refuses named:
    not an object, a key naming no declared leg, an
    unknown kind, a missing or empty field, and a local
    manifest's declaration (the form is the Colab form)."""
    clone = load_pkg(tmp_path)["payload_clone"]
    assert "must be an object" in clone.payload_error(_job(payload=["x"]))
    err = clone.payload_error(_job(payload={"nope.bin": ORIGIN_SOURCE}))
    assert "not among the manifest's upload legs" in err
    err = clone.payload_error(
        _job(payload={"payload.bin": {"kind": "carrier-pigeon"}}))
    assert "not a declared source" in err
    err = clone.payload_error(_job(payload={
        "payload.bin": {"kind": "origin", "repo": "r", "path": "p"}}))
    assert "missing its branch field" in err
    err = clone.payload_error(_job(payload={
        "part01.parquet": {"kind": "origin", "repo": "r",
                           "branch": "b", "path": ""}}))
    assert "path must be a non-empty string" in err
    local = _job(venue="local", payload={"payload.bin": ORIGIN_SOURCE})
    assert "the clone form is the Colab form" in clone.payload_error(local)


def test_routing_face_is_not_a_leg_declaration(tmp_path):
    """The payload object is shared: its `route` and
    `partition` keys are payloadcheck's routing face, not
    leg declarations — this validator reserves them and
    the parse never surfaces them as sources, while a
    source object (a dict carrying `kind`) under either
    key still reads as a leg declaration and refuses as
    one when it names no declared leg. A routing face and
    leg declarations coexist on the one object."""
    clone = load_pkg(tmp_path)["payload_clone"]
    for face in ({"route": "transfer"}, {"route": "data-manifest"}):
        assert clone.payload_error(_job(payload=face)) is None
        assert clone.parse_payload_sources(_job(payload=face)) == {}
    partition = {"partition": {"parts": 40, "part_bytes": 32 * 1024 * 1024,
                               "resume": "per-part"}}
    assert clone.payload_error(_job(payload=partition)) is None
    assert clone.parse_payload_sources(_job(payload=partition)) == {}
    both = {"route": "transfer", "payload.bin": ORIGIN_SOURCE}
    assert clone.payload_error(_job(payload=both)) is None
    assert clone.parse_payload_sources(_job(payload=both)) == {
        "payload.bin": ORIGIN_SOURCE}
    for key in ("route", "partition"):
        err = clone.payload_error(_job(payload={key: ORIGIN_SOURCE}))
        assert "not among the manifest's upload legs" in err


def test_both_validators_accept_a_routing_declared_over_cap_leg(tmp_path):
    """The schema contradiction's specimen: a manifest
    leg over the channel cap declaring its transfer
    routing validates clean through BOTH validators —
    payload_clone's payload_error (the routing key is not
    a leg) and payloadcheck's refusal_for_uploads (the
    declared routing stands the SINGULAR refusal down).
    The same leg with no routing declaration still
    refuses SINGULAR, and the partition face validates
    through both the same way."""
    clone = load_pkg(tmp_path)["payload_clone"]
    pc = load_module("payloadcheck", REPO / "sync" / "runner" / "payloadcheck.py")
    big = tmp_path / "big.bin"
    with open(big, "wb") as fh:
        fh.write(b"\0" * (pc.CAP + 1))
    routed = {"venue": "colab", "uploads": ["big.bin"],
              "payload": {"route": "transfer"}}
    assert clone.payload_error(routed) is None
    assert pc.refusal_for_uploads(routed, tmp_path) is None
    partitioned = {"venue": "colab", "uploads": ["big.bin"],
                   "payload": {"partition": {
                       "parts": 40, "part_bytes": 32 * 1024 * 1024,
                       "resume": "per-part"}}}
    assert clone.payload_error(partitioned) is None
    assert pc.refusal_for_uploads(partitioned, tmp_path) is None
    undeclared = {"venue": "colab", "uploads": ["big.bin"]}
    assert clone.payload_error(undeclared) is None
    refusal = pc.refusal_for_uploads(undeclared, tmp_path)
    assert refusal is not None and "singular" in refusal


def test_payload_fire_error_registry(tmp_path):
    """The fire-time verdict resolves an origin leg's
    registry key or refuses in seconds."""
    clone = load_pkg(tmp_path)["payload_clone"]

    class Registry:
        @staticmethod
        def load_local_registry(repo):
            return {"repos": {}}

        @staticmethod
        def get_entry(registry, key):
            if key != "known":
                raise ValueError(f"repo {key!r} is not in the registry")
            return key, {"clone_url": "git@example.invalid:known.git"}

    job = _job(payload={"payload.bin": ORIGIN_SOURCE})
    err = clone.payload_fire_error(job, repo=tmp_path, repo_registry=Registry)
    assert "not in the registry" in err
    known = _job(payload={"payload.bin": {**ORIGIN_SOURCE, "repo": "known"}})
    assert clone.payload_fire_error(known, repo=tmp_path,
                                    repo_registry=Registry) is None


# --- Presence ------------------------------------------------------------


def test_presence_exempts_clone_declared_legs(tmp_path):
    """A clone-declared leg is present at its source: the
    presence pass demands no local file for it, while an
    undeclared leg's absence still refuses named."""
    shape = load_pkg(tmp_path)["manifest_shape"]
    base = tmp_path / "base"
    base.mkdir()
    job = {"uploads": ["gone.bin"],
           "payload": {"gone.bin": ORIGIN_SOURCE}}
    assert shape.presence_error(job, uploads_base=base) is None
    undeclared = {"uploads": ["gone.bin"]}
    err = shape.presence_error(undeclared, uploads_base=base)
    assert "not found" in err


# --- The launch drive ----------------------------------------------------


def test_drive_origin_clone_lands_the_leg(tmp_path):
    """An origin leg clones on-session and lands in the
    run's upload directory: the bytes are the source
    repo's, and the readback names the cloned head — the
    record face folds both in as clone-origin."""
    seed = tmp_path / "seed"
    seed.mkdir()
    _git(seed, "init", "-q", "-b", "main")
    (seed / "data").mkdir()
    payload = b"clone-form payload bytes\n"
    (seed / "data" / "payload.bin").write_bytes(payload)
    _git(seed, "add", ".")
    _git(seed, "-c", "user.name=t", "-c", "user.email=t@t",
         "commit", "-q", "-m", "seed")
    head = _git(seed, "rev-parse", "HEAD")
    mods = load_pkg(tmp_path, entries={
        "origin-repo": {"clone_url": str(seed)}})
    clone = mods["payload_clone"]
    error, info = clone.drive_payload_leg(
        "sess", "run-1", "payload.bin", ORIGIN_SOURCE)
    assert error is None, error
    landed = mods["content"] / "runs" / "run-1" / "payload.bin"
    assert landed.read_bytes() == payload
    assert info == {"head": head, "bytes": len(payload)}
    face = clone.payload_leg_face("payload.bin", ORIGIN_SOURCE, info)
    assert face["form"] == "clone-origin"
    assert face["head"] == head and face["branch"] == "main"
    assert clone.transfer_leg_face("plain.txt") == {
        "name": "plain.txt", "form": "transfer"}


def test_drive_origin_clone_names_a_missing_path(tmp_path):
    """A path that does not stand in the clone is the
    leg's named launch failure, not a missing file
    discovered inside the job."""
    seed = tmp_path / "seed"
    seed.mkdir()
    _git(seed, "init", "-q", "-b", "main")
    (seed / "other.txt").write_text("x\n")
    _git(seed, "add", ".")
    _git(seed, "-c", "user.name=t", "-c", "user.email=t@t",
         "commit", "-q", "-m", "seed")
    mods = load_pkg(tmp_path, entries={
        "origin-repo": {"clone_url": str(seed)}})
    error, info = mods["payload_clone"].drive_payload_leg(
        "sess", "run-2", "payload.bin", ORIGIN_SOURCE)
    assert error is not None and "does not stand in the clone" in error
    assert info is None


# --- The probe -----------------------------------------------------------


def test_probe_clone_convertible_and_size_verdicts(tmp_path):
    """The probe's manifest mode: a declared leg reads
    CLONE with its source named; an undeclared leg the
    census shows on origin reads CONVERTIBLE with the
    origin named; a leg in neither reads its size verdict
    (here SINGULAR, path not found) and the exit is 2."""
    job_dir = tmp_path / "specimen"
    job_dir.mkdir()
    (job_dir / "job.json").write_text(json.dumps({
        "name": "specimen",
        "script": "adapters/colab/jobs/specimen/run.sh",
        "uploads": [
            "adapters/colab/jobs/specimen/payload.bin",
            "adapters/colab/jobs/specimen/plain.txt",
            "adapters/colab/jobs/specimen/absent.bin",
        ],
        "payload": {"payload.bin": ORIGIN_SOURCE},
    }))
    census = {"jobs": [{
        "name": "specimen",
        "legs": [
            {"entry": "adapters/colab/jobs/specimen/payload.bin",
             "cls": "CLONE-ORIGIN", "repo": "origin-repo",
             "path": "pipeline/venue/adapters/colab/jobs/specimen/payload.bin"},
            {"entry": "adapters/colab/jobs/specimen/plain.txt",
             "cls": "CLONE-ORIGIN", "repo": "origin-repo",
             "path": "pipeline/venue/adapters/colab/jobs/specimen/plain.txt"},
            {"entry": "adapters/colab/jobs/specimen/absent.bin",
             "cls": "TRANSFER-ONLY"},
        ],
    }]}
    census_path = tmp_path / "census.json"
    census_path.write_text(json.dumps(census))
    env = dict(os.environ)
    env["VENUE_PAYLOAD_CENSUS"] = str(census_path)
    r = sp.run([sys.executable, str(PROBE), str(job_dir)],
               capture_output=True, text=True, env=env)
    assert "payload.bin CLONE origin repo=origin-repo" in r.stdout
    assert "plain.txt CONVERTIBLE origin repo=origin-repo" in r.stdout
    assert "absent.bin SINGULAR" in r.stdout
    assert r.returncode == 2
