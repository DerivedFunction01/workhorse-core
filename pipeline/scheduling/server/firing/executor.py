"""Execution of one scripted entry (spec Step 3 / EC-5–EC-8).

Runs the entry's argv in its own subprocess group, captures
stdout/stderr keeping only the tail up to the configured cap (the
process is never killed for output alone, EC-6), and classifies
the run: ok, failure (exit outside ok_exit_codes, or a fail_patterns
hit on an ok exit, EC-7), timeout, or spawn_error (EC-8).

Timeout (EC-5, trusted class): every entry this executor fires is
a registry job — built-in machinery, trusted by origin. A trusted
run is never killed for exceeding its budget: the timeout is
recorded, the process is DETACHED (left running, unsignalled), and
the result carries its pid so the run stays observable. The kill
path survives only on the agent-started (untrusted) surface, the
ops executor, which never travels this code. The engine keeps the
job marked running until the detached process exits on its own,
so the no-self-overlap rule (EC-1) follows the process, not the
record.
"""
import os
import sys
import subprocess
import threading

from .. import registry as registry_mod
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_scheduling_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env_home = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env_home
_env_spec.loader.exec_module(env_home)
class TailBuffer:
    def __init__(self, cap):
        self.cap = cap
        self._buf = bytearray()
        self._lock = threading.Lock()

    def feed(self, chunk):
        with self._lock:
            self._buf.extend(chunk)
            overflow = len(self._buf) - self.cap
            if overflow > 0:
                del self._buf[:overflow]

    def text(self):
        with self._lock:
            return bytes(self._buf).decode("utf-8", errors="replace")


def _pump(stream, tail):
    try:
        while True:
            chunk = stream.read(8192)
            if not chunk:
                break
            tail.feed(chunk)
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except OSError:
            pass


class RunResult:
    def __init__(self, job_id, due):
        self.job_id = job_id
        self.due = due
        self.status = "ok"          # ok | failure | timeout | spawn_error
        self.exit_code = None
        self.pid = None             # child pid, set on a detached timeout
        self.detached = False       # trusted timeout: recorded, not killed
        self.proc = None            # live handle on a detached timeout
        self.matched_pattern = None
        self.stdout_tail = ""
        self.stderr_tail = ""
        self.error = None

    @property
    def output(self):
        return (self.stdout_tail + "\n" + self.stderr_tail).strip()

    def detail(self):
        return {
            "exit_code": self.exit_code,
            "pid": self.pid,
            "detached": self.detached,
            "matched_pattern": self.matched_pattern,
            "error": self.error,
            "stdout_tail": self.stdout_tail[-2000:],
            "stderr_tail": self.stderr_tail[-2000:],
        }


def _build_env(entry):
    env = dict(env_home.mapping())
    for name in entry.get("run", {}).get("env_names") or []:
        if env_home.has(name):
            env[name] = env_home.require(name)
    # The fire-time config seam (contract 09): the entry
    # record is re-read on every tick's rescan, so the block
    # as it stands at fire time is what resolves here — a
    # config saved since the last fire governs this one,
    # with no restart. The mapping is declared per knob on
    # the block itself (registry.config_env); an entry with
    # no block, or no knob declaring a variable, fires with
    # exactly the environment above.
    env.update(registry_mod.config_env(entry))
    return env


def run_entry(entry, due, capture_cap):
    result = RunResult(entry.id, due)
    run = entry.get("run", {})
    argv = run.get("argv")
    if run.get("shell"):
        cmd = ["bash", "-c", argv] if isinstance(argv, str) else argv
    else:
        cmd = list(argv)
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=run.get("cwd") or None,
            env=_build_env(entry),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except (OSError, ValueError) as exc:
        result.status = "spawn_error"
        result.error = str(exc)
        return result
    out_tail, err_tail = TailBuffer(capture_cap), TailBuffer(capture_cap)
    threads = [
        threading.Thread(target=_pump, args=(proc.stdout, out_tail), daemon=True),
        threading.Thread(target=_pump, args=(proc.stderr, err_tail), daemon=True),
    ]
    for thread in threads:
        thread.start()
    try:
        proc.wait(timeout=entry.timeout_secs)
        result.exit_code = proc.returncode
    except subprocess.TimeoutExpired:
        # Trusted class (EC-5): record the timeout and detach.
        # The process is left running and unsignalled; its exit
        # is unobserved here, so exit_code stays None and the pid
        # + handle ride the result — the engine waits on the
        # handle to keep the overlap guard on the process.
        result.status = "timeout"
        result.pid = proc.pid
        result.detached = True
        result.proc = proc
        result.stdout_tail = out_tail.text()
        result.stderr_tail = err_tail.text()
        return result
    for thread in threads:
        thread.join(timeout=5)
    result.stdout_tail = out_tail.text()
    result.stderr_tail = err_tail.text()
    if result.status == "timeout":
        return result
    report = entry.report
    if result.exit_code not in report["ok_exit_codes"]:
        result.status = "failure"
        return result
    combined = result.stdout_tail + "\n" + result.stderr_tail
    for pattern in report["fail_patterns"]:
        if pattern in combined:
            result.status = "failure"
            result.matched_pattern = pattern
            return result
    result.status = "ok"
    return result
