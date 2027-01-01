"""Shared harness for the runner fake leaves (the split of the
former tests/test_runner_fake.py, consolidation Lane A).
Owns the fixtures import (the CLI environment builder lives in
"""

import hashlib
import importlib.util
import io
import itertools
import json
import os
import shutil
import subprocess
import sys
import traceback
import types
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
FAKE = REPO / "tests" / "fixtures" / "fake_colab.py"

sys.path.insert(0, str(REPO / "tests" / "fixtures"))
import module_loader  # noqa: E402
from env_fixtures import runner_env as _base_runner_env  # noqa: E402


def runner_env(tmp_path, **extra):
    env = _base_runner_env(tmp_path, **extra)
    # The suite's ops fake serves the wire protocol on a
    # loopback port for subprocesses no in-process patch
    # can reach (the conftest exports its coordinates):
    # plant them under the endpoint names the spawned
    # venue-run's ops client resolves, replacing the
    # fail-closed session values this env inherits.
    port = os.environ.get("VENUE_OPS_FAKE_PORT")
    token_dir = os.environ.get("VENUE_OPS_FAKE_TOKEN_DIR")
    if port and token_dir:
        env["SCHEDULER_HOST"] = "127.0.0.1"
        env["SCHEDULER_PORT"] = port
        env["SCHED_OPS_TOKEN_DIR"] = token_dir
    return env


def control_sha(seed: str, unit: int) -> str:
    payload = hashlib.sha256(f"{seed}:{unit}".encode()).hexdigest().encode() * 64
    return hashlib.sha256(payload).hexdigest()


def run_bin(env):
    return Path(env["TEST_REPO_ROOT"]) / "bin" / "venue-run"


def runs_dir(env):
    return Path(env["TEST_REPO_ROOT"]) / "results" / "runs"


def run_verb(env, *argv):
    return subprocess.run([sys.executable, str(run_bin(env)), *argv], capture_output=True, text=True, env=env, timeout=300)


def outbox_events(env):
    path = Path(env["VENUE_RUNNER_VAR"]) / "ui-outbox.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def terminal_events(env, run_id):
    # The outbox stands in the record store now (its
    # outbox table, served by outbox_after); the file face
    # the harness used to read is the drained copy a UI
    # consumer writes, and no consumer runs in the fixture.
    store = _store(runs_dir(env))
    return [e for e in store.outbox_after(0)
            if e.get("kind") == "run-terminal"
            and e.get("detail", {}).get("run_id") == run_id]


def logging_wrapper(tmp_path):
    """A COLAB_BIN wrapper that journals every invocation's argv
    (one JSON list per line) and delegates to the real fake."""
    wrapper = tmp_path / "wrapper_colab.py"
    wrapper.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, subprocess, sys\n"
        "from pathlib import Path\n"
        "state = Path(os.environ['FAKE_COLAB_STATE'])\n"
        "state.mkdir(parents=True, exist_ok=True)\n"
        "with (state / 'cli-calls.log').open('a') as fh:\n"
        "    fh.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "sys.exit(subprocess.run([sys.executable, os.environ['FAKE_COLAB_REAL'], *sys.argv[1:]]).returncode)\n"
    )
    wrapper.chmod(0o755)
    return wrapper


def cli_calls(env):
    log = Path(env["FAKE_COLAB_STATE"]) / "cli-calls.log"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines() if line.strip()]


def _fire_smoke(env):
    r = subprocess.run([sys.executable, str(run_bin(env)), "smoke"], capture_output=True, text=True, env=env, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout)


_STORE_CLASS = None


def _store_class():
    """The runner's record-store class, loaded as a
    package leaf: records_store imports its siblings
    (records_face, foundation, outcome), so it loads
    inside a unit package over sync/runner with the
    foundation and outcome the suite's other units
    stub, never as a bare file."""
    global _STORE_CLASS
    if _STORE_CLASS is not None:
        return _STORE_CLASS
    package = types.ModuleType("runner_fake_records_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_fake_records_unit"] = package
    foundation = types.ModuleType("runner_fake_records_unit.foundation")
    foundation.REPO = REPO
    foundation.RUNS = REPO / "results" / "runs"
    foundation.RUNS_DB = REPO / "results" / "runs.db"
    foundation.VENUE = "colab"
    foundation.now = lambda: "2026-12-13T00:00:00+00:00"
    foundation.epoch = _stamp_epoch
    foundation.staged_write = \
        lambda path, data: Path(path).write_bytes(data)
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py"))
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    sys.modules["runner_fake_records_unit.foundation"] = foundation
    outcome = types.ModuleType("runner_fake_records_unit.outcome")
    outcome.classify_outcome = lambda rec: None
    outcome.TERMINAL_STATES = ("complete", "failed", "orphaned")
    sys.modules["runner_fake_records_unit.outcome"] = outcome
    module_loader.load_module(
        "runner_fake_records_unit.records_face",
        REPO / "sync" / "runner" / "records_face.py", register=True)
    module = module_loader.load_module(
        "runner_fake_records_unit.records_store",
        REPO / "sync" / "runner" / "records_store.py", register=True)
    _STORE_CLASS = module.Store
    return _STORE_CLASS


def _stamp_epoch(value):
    if not value:
        return None
    from datetime import datetime

    try:
        return datetime.fromisoformat(
            str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _store(runs):
    """The record store standing beside a runs dir: the
    runner's records live in the store, the file tree
    beside it is the retired form."""
    return _store_class()(Path(runs).parent / "runs.db")


def read_record(runs, run_id):
    """A record as the runner reads it: from the store."""
    return _store(runs).read(run_id)


def write_record(runs, rec):
    """Seed or restamp a record in both forms the suite's
    readers use: the store (the runner's own reads) and
    the file beside it (the suite's file-face readers)."""
    _store(runs).append_with_outbox(rec)
    path = Path(runs) / f"{rec['run_id']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec))
    return path


def _write_run_record(runs, run_id, session, state="running",
                      job="smoke", started="2000-01-01T00:00:00+00:00"):
    # The venue stamp every real record carries (records
    # ._prepare stamps it at birth): the unified entry's
    rec = {"run_id": run_id, "job": job, "venue": "colab",
           "session": session, "state": state, "started_at": started}
    return write_record(runs, rec)


def flaky_wrapper(tmp_path):
    """A COLAB_BIN wrapper with a test-controlled failure budget,
    steered by a JSON control file in the fake state dir:
    fail_reads refuses that many reader execs — a reader exec
    is the poll's bounded read of the run's session state,
    whose argv carries the checked-in reader runner as its
    -f file (sync/runner/remote/reader.py in production
    form). The budget keys on that argv shape, never on a
    name the payload happens to carry.
    """
    wrapper = tmp_path / "flaky_colab.py"
    wrapper.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, subprocess, sys\n"
        "from pathlib import Path\n"
        "state = Path(os.environ['FAKE_COLAB_STATE'])\n"
        "ctl_path = state / 'flaky.json'\n"
        "ctl = json.loads(ctl_path.read_text()) if ctl_path.exists() else {}\n"
        "args = sys.argv[1:]\n"
        "if 'exec' in args and any(a.endswith('/remote/reader.py') for a in args):\n"
        "    left = int(ctl.get('fail_reads', 0))\n"
        "    if left > 0:\n"
        "        ctl['fail_reads'] = left - 1\n"
        "        ctl_path.write_text(json.dumps(ctl))\n"
        "        print('flaky wrapper: reader refused', file=sys.stderr)\n"
        "        sys.exit(1)\n"
        "sys.exit(subprocess.run([sys.executable, os.environ['FAKE_COLAB_REAL'], *args]).returncode)\n"
    )
    wrapper.chmod(0o755)
    return wrapper


def flaky_env(tmp_path, ctl=None):
    env = runner_env(tmp_path)
    env.update(COLAB_BIN=str(flaky_wrapper(tmp_path)), FAKE_COLAB_REAL=str(FAKE))
    if ctl is not None:
        state = Path(env["FAKE_COLAB_STATE"])
        state.mkdir(parents=True, exist_ok=True)
        (state / "flaky.json").write_text(json.dumps(ctl))
    return env


def set_flaky_ctl(env, ctl):
    state = Path(env["FAKE_COLAB_STATE"])
    state.mkdir(parents=True, exist_ok=True)
    (state / "flaky.json").write_text(json.dumps(ctl))


def _detach_smoke(env):
    r = subprocess.run([sys.executable, str(run_bin(env)), "smoke", "--detach"], capture_output=True, text=True, env=env, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout)


def install_bare_job(env, name, exit_code, uploads=None, payload_route=None):
    """Replace the fixture repo's jobs symlink with a real dir
    holding one checkpoint-less job: its payload writes its
    """
    root = Path(env["TEST_REPO_ROOT"])
    jobs_dir = root / "adapters" / "colab" / "jobs"
    if jobs_dir.is_symlink():
        jobs_dir.unlink()
    job_dir = jobs_dir / name
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "payload.py").write_text(
        "import argparse, sys\n"
        "from pathlib import Path\n"
        "ap = argparse.ArgumentParser()\n"
        "ap.add_argument('--out', required=True)\n"
        "a = ap.parse_args()\n"
        "out = Path(a.out)\n"
        "out.mkdir(parents=True, exist_ok=True)\n"
        "(out / 'result.txt').write_text('bare-result\\n')\n"
        f"sys.exit({exit_code})\n"
    )
    manifest = {"name": name, "script": f"adapters/colab/jobs/{name}/payload.py", "args": [], "outputs": ["result.txt"], "shape": "cpu-highram", "checkpoint_pull_seconds": 1, "timeout": 180, "footprint": {"workers": 1}}
    if uploads:
        manifest["uploads"] = uploads
    if payload_route:
        manifest["payload"] = {"route": payload_route}
    (job_dir / "job.json").write_text(json.dumps(manifest))
    return job_dir


def upload_sleep_wrapper(tmp_path):
    """A COLAB_BIN wrapper that holds before delegating an
    upload of one named file (ctl {"sleep_upload_named":
    """
    wrapper = tmp_path / "uploadsleep_colab.py"
    wrapper.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, subprocess, sys, time\n"
        "from pathlib import Path\n"
        "state = Path(os.environ['FAKE_COLAB_STATE'])\n"
        "ctl_path = state / 'uploadsleep.json'\n"
        "ctl = json.loads(ctl_path.read_text()) if ctl_path.exists() else {}\n"
        "args = sys.argv[1:]\n"
        "if 'upload' in args and ctl.get('sleep_upload_named') and any(ctl['sleep_upload_named'] in a for a in args):\n"
        "    (state / 'uploadsleep-entered').write_text(json.dumps(args))\n"
        "    deadline = time.monotonic() + float(ctl.get('sleep_seconds', 60))\n"
        "    while time.monotonic() < deadline and not (state / 'uploadsleep-release').exists():\n"
        "        time.sleep(0.2)\n"
        "sys.exit(subprocess.run([sys.executable, os.environ['FAKE_COLAB_REAL'], *args]).returncode)\n"
    )
    wrapper.chmod(0o755)
    return wrapper


# --- The in-process fake venue (the determinism cure) -----------------
# Two leaves' end-to-end fires were live-process/timing-shaped:

FAKE_NEW_HELP = """
 Usage: colab new [OPTIONS]

 Create a new session

  Options:
  --session   -s      <str>  Session name
  --tpu               <str>  TPU accelerator variant. Supported: v5e1, v6e1.
  --gpu               <str>  GPU accelerator variant. Supported: T4, L4, G4,
                             H100, A100.
  --high-mem                 Request a high-RAM machine shape (CPU, T4, A100,
                             etc.). Requires a paid entitlement.
                             Ignored for accelerators that only offer a single
                             shape (L4, v5e1).
  --help      -h             Show this message and exit
"""


def _parse_cli(argv):
    """fake_colab.parse, minus the --auth strip (the funnel's
    callers pass verb-first argv; FakeVenue sits where the
    """
    args = list(argv)
    if args[:1] == ["--auth"]:
        args = args[2:]
    cmd, opts, pos = args[0], {}, []
    i = 1
    while i < len(args):
        a = args[i]
        if a in ("-s", "--timeout", "-f", "--gpu", "--tpu"):
            opts[a] = args[i + 1]
            i += 2
        elif a == "--":
            pos.extend(args[i + 1 :])
            break
        elif a.startswith("-"):
            i += 1
        else:
            pos.append(a)
            i += 1
    return cmd, opts, pos


def _venue_subprocess(root):
    """The subprocess module as a venue payload sees it: real,
    except the process table is the venue's own (a pgrep finds
    """
    real = subprocess
    shim = types.ModuleType("subprocess")
    for name in ("PIPE", "STDOUT", "DEVNULL", "CompletedProcess", "TimeoutExpired", "CalledProcessError", "SubprocessError"):
        setattr(shim, name, getattr(real, name))

    def run(cmd, *args, **kwargs):
        argv = [str(c) for c in cmd] if isinstance(cmd, (list, tuple)) else None
        if argv and argv[0] == "pgrep":
            return real.CompletedProcess(argv, 1, "", "")
        return real.run(cmd, *args, **kwargs)

    class _SyncPopen:
        """A Popen that has already finished: the launched
        command ran to completion inside the launch."""

        def __init__(self, completed):
            self._completed = completed
            self.returncode = completed.returncode
            self.stdout = completed.stdout
            self.stderr = completed.stderr

        def wait(self, timeout=None):
            return self.returncode

        def poll(self):
            return self.returncode

        def communicate(self, input=None, timeout=None):
            return self.stdout, self.stderr

        def kill(self):
            pass

        def terminate(self):
            pass

    def popen(cmd, *args, **kwargs):
        argv = [str(c) for c in cmd]
        if argv and argv[0] == "nohup":
            argv = argv[1:]
        if argv and argv[0] in ("python3", "python"):
            argv[0] = sys.executable
        kwargs.pop("start_new_session", None)
        kwargs.pop("preexec_fn", None)
        kwargs.pop("restore_signals", None)
        kwargs.setdefault("cwd", str(root))
        return _SyncPopen(real.run(argv, *args, **kwargs))

    shim.run = run
    shim.Popen = popen
    return shim


class FakeVenue:
    """An in-process fake of the colab CLI, callable with the
    funnel's own signature (colab(*args, timeout=...) ->
    """

    def __init__(self, state_dir):
        self.state = Path(state_dir)
        self.calls = []

    def session_dir(self, name):
        return self.state / "sessions" / name

    def live_names(self):
        base = self.state / "sessions"
        if not base.exists():
            return []
        return sorted(d.name for d in base.iterdir() if (d / "ACTIVE").exists())

    def _write_binding(self, name, argv):
        # The real CLI records a local binding for a session it
        # creates, with an endpoint whose class names the shape
        cls = os.environ.get("FAKE_COLAB_FORCE_CLASS") or ("hm" if "--high-mem" in argv else "s")
        binding_path = Path.home() / ".config" / "colab-cli" / "sessions.json"
        try:
            token_text = (binding_path.parent / "token.json").read_text()
        except OSError:
            token_text = ""
        if "fake" not in token_text:
            return
        try:
            binding = json.loads(binding_path.read_text()) if binding_path.exists() else {}
        except (OSError, json.JSONDecodeError):
            binding = {}
        if isinstance(binding, dict):
            binding[name] = {"endpoint": f"https://m-{cls}-fake.prod.r.tunnel.invalid"}
            binding_path.parent.mkdir(parents=True, exist_ok=True)
            binding_path.write_text(json.dumps(binding))

    def _exec(self, session, file_arg):
        """Run one exec'd payload inside the session sandbox,
        in-process: the payload's prints are its stdout, its
        """
        root = self.session_dir(session)
        root.mkdir(parents=True, exist_ok=True)
        local_f = root / Path(file_arg).name
        if not local_f.exists():
            shutil.copy2(file_arg, local_f)
        source = local_f.read_text()
        out_buf, err_buf = io.StringIO(), io.StringIO()
        real_subprocess_module = sys.modules["subprocess"]
        old_cwd, old_argv = os.getcwd(), sys.argv
        rc = 0
        sys.modules["subprocess"] = _venue_subprocess(root)
        try:
            os.chdir(root)
            sys.argv = [str(local_f)]
            with redirect_stdout(out_buf), redirect_stderr(err_buf):
                exec(compile(source, str(local_f), "exec"), {"__name__": "__main__", "__file__": str(local_f)})
        except SystemExit as exc:
            code = exc.code
            rc = code if isinstance(code, int) else (0 if code is None else 1)
        except BaseException:  # noqa: BLE001 — a payload crash is exit 1 + its traceback, as under the CLI
            err_buf.write(traceback.format_exc())
            rc = 1
        finally:
            sys.modules["subprocess"] = real_subprocess_module
            os.chdir(old_cwd)
            sys.argv = old_argv
        out = out_buf.getvalue()
        if local_f.name == "misplaced-probe.py":
            # Production shape, as in fake_colab.py: the real
            # CLI's exec stdout opens with its update-check
            out = "\n[colab] A new version of Colab CLI is available: 0.8.0 (current: 0.7.5)\n[colab] Run 'colab update' to update.\n\n" + out
        return rc, out, err_buf.getvalue()

    def __call__(self, *args, timeout=None):
        argv = [str(a) for a in args]
        self.calls.append(tuple(argv))
        cmd, opts, pos = _parse_cli(argv)
        name = opts.get("-s", "default")
        root = self.session_dir(name)
        rc, out, err = 0, "", ""
        if cmd == "version":
            out = "google-colab-cli 0.7.5 (fake)\n"
        elif cmd == "new":
            if "--help" in argv:
                out = FAKE_NEW_HELP
            else:
                root.mkdir(parents=True, exist_ok=True)
                (root / "ACTIVE").write_text("1")
                self._write_binding(name, argv)
                out = f"session {name} created (fake)\n"
        elif cmd == "stop":
            (root / "ACTIVE").unlink(missing_ok=True)
            out = f"session {name} stopped (fake)\n"
        elif cmd == "sessions":
            out = json.dumps(self.live_names()) + "\n"
        elif cmd == "status":
            out = f"session {name}: {'active' if (root / 'ACTIVE').exists() else 'stopped'} (fake)\n"
        elif cmd == "usage":
            out = "balance: 500 CU (fake)\n"
        elif cmd == "install":
            out = f"installed (fake): {' '.join(pos)}\n"
        elif cmd == "upload":
            src = Path(pos[0])
            remote = pos[1] if len(pos) > 1 else src.name
            dest = root / (remote[len("/content/") :] if remote.startswith("/content/") else remote)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            out = f"uploaded {src.name} (fake)\n"
        elif cmd == "download":
            remote = pos[0]
            if remote.startswith("/content/"):
                remote = remote[len("/content/") :]
            src_f, dest = root / remote, Path(pos[1])
            if not src_f.exists():
                err = f"fake download: no such remote file {pos[0]}\n"
                rc = 1
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_f, dest)
                out = f"downloaded {pos[0]} (fake)\n"
        elif cmd in ("exec", "run"):
            f = opts.get("-f") or (pos[0] if pos else None)
            if not f:
                err = "fake exec: no file\n"
                rc = 1
            else:
                rc, out, err = self._exec(name, f)
        else:
            err = f"fake colab: unimplemented {cmd}\n"
            rc = 1
        return subprocess.CompletedProcess(argv, rc, out, err)


_INPROC_SEQ = itertools.count()


def runner_inprocess(tmp_path, monkeypatch):
    """The in-process runner fake: the fixture environment
    applied to THIS process, a fresh sync/runner package loaded
    """
    env = runner_env(tmp_path)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    venue = FakeVenue(env["FAKE_COLAB_STATE"])
    root = Path(env["TEST_REPO_ROOT"])
    # A previous load's registrations would serve this load the
    # FIRST fixture's modules: bin/_load is imported by name,
    for stale in ("_load", "lease"):
        sys.modules.pop(stale, None)
    name = f"runner_inproc_{next(_INPROC_SEQ)}"
    pkg = module_loader.load_module(name, root / "sync" / "runner" / "__init__.py", register=True, search_locations=[str(root / "sync" / "runner")])
    main_mod = sys.modules[f"{name}.main"]
    dispatch_mod = sys.modules[f"{name}.dispatch"]
    execute_mod = sys.modules[f"{name}.execute"]
    for leaf in (pkg.foundation, pkg.reader, pkg.sweep, pkg.launch, pkg.pull, main_mod, dispatch_mod, execute_mod):
        leaf.colab = venue
    main_mod.mirror = lambda op: None
    dispatch_mod.mirror = lambda op: None
    execute_mod.mirror = lambda op: None
    pkg.verbs.mirror = lambda op: None
    return env, venue, pkg


def upload_fail_wrapper(tmp_path):
    """A COLAB_BIN wrapper that fails uploads of one named file
    (ctl {"fail_upload_named": "name"} in the fake state dir),
    """
    wrapper = tmp_path / "uploadfail_colab.py"
    wrapper.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, subprocess, sys\n"
        "from pathlib import Path\n"
        "state = Path(os.environ['FAKE_COLAB_STATE'])\n"
        "ctl_path = state / 'uploadfail.json'\n"
        "ctl = json.loads(ctl_path.read_text()) if ctl_path.exists() else {}\n"
        "args = sys.argv[1:]\n"
        "if 'upload' in args and ctl.get('fail_upload_named') and any(ctl['fail_upload_named'] in a for a in args):\n"
        "    print('uploadfail wrapper: upload refused', file=sys.stderr)\n"
        "    sys.exit(1)\n"
        "sys.exit(subprocess.run([sys.executable, os.environ['FAKE_COLAB_REAL'], *args]).returncode)\n"
    )
    wrapper.chmod(0o755)
    return wrapper
