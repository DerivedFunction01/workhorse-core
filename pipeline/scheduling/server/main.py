"""Thin wiring: resolve config, take the single-instance lock,
build the engine, serve HTTP on the platform serving core,
tick on the main thread. Nothing else lives here."""
import importlib.util
import os
import sys
import time

from . import bootrecord, paths
from . import config as config_mod
from .firing.engine import Engine, LockError
from .serving.http import make_server
from dispatch.stateio import StateError

# The unified argv contract home (pipeline/platform/argv.py),
# loaded by location under a private name — the tree's
# standing seam for platform modules.
_argv_spec = importlib.util.spec_from_file_location(
    "pipeline_platform_argv",
    os.path.join(paths.PIPELINE_ROOT, "platform", "argv.py"))
platform_argv = importlib.util.module_from_spec(_argv_spec)
_argv_spec.loader.exec_module(platform_argv)

DECLARATION = {
    "name": "server",
    "summary": "the scheduler server",
    "flags": {
        "config": {"takes_value": True,
                   "help": "the live config to boot under "
                           "(--config P and --config=P are "
                           "the same flag)"},
    },
}

# Tick guards (F-14): a floor under the cadence, recovery
# with backoff when a tick raises, and sleeps anchored to
# a monotonic deadline so tick time never drifts the loop.
MIN_TICK_SECS = 0.5
MAX_TICK_BACKOFF_SECS = 300


def _tick_loop(engine, tick_secs):
    """Tick on a monotonic cadence until KeyboardInterrupt.
    A tick that raises is logged and backed off; the loop
    itself never dies on a tick failure."""
    failures = 0
    deadline = time.monotonic()
    while True:
        deadline += tick_secs
        try:
            engine.tick()
        except Exception as exc:  # noqa: BLE001 — recovery is the point
            failures += 1
            backoff = min(tick_secs * 2 ** failures,
                          MAX_TICK_BACKOFF_SECS)
            print(f"scheduler: tick failed failures={failures} "
                  f"backoff={backoff}s error={exc!r}",
                  file=sys.stderr, flush=True)
            deadline = time.monotonic() + backoff
        else:
            failures = 0
        delay = deadline - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        elif delay < -tick_secs:
            deadline = time.monotonic()


def main(argv=None):
    started_monotonic = time.monotonic()
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        parsed = platform_argv.parse(DECLARATION, argv)
    except platform_argv.UsageError as exc:
        print(f"scheduler: {exc}", file=sys.stderr)
        print(platform_argv.help_text(DECLARATION),
              file=sys.stderr, end="")
        return platform_argv.USAGE_EXIT
    if "help" in parsed:
        print(parsed["help"], end="")
        return 0
    config_path = (parsed["flags"]["config"]
                   or config_mod.default_config_path())
    try:
        config_mod.require_live_config(config_path)
        values, sources = config_mod.resolve(config_path)
    except config_mod.ConfigError as exc:
        print(f"scheduler: {exc}", file=sys.stderr)
        return 2
    if values["tick_secs"] < MIN_TICK_SECS:
        print(f"scheduler: tick_secs {values['tick_secs']} is "
              f"below the {MIN_TICK_SECS}s floor — refusing to start",
              file=sys.stderr)
        return 2
    engine = Engine(values)
    try:
        engine.acquire_lock()
    except LockError as exc:
        print(f"scheduler: {exc}", file=sys.stderr)
        return 2
    engine.start_stackdump()
    # The durable boot record (bootrecord.py): opened
    # only once the lock is held, so a refused second
    # instance never records a boot; stamped ready once
    # the server is started. A record failure prints and
    # the serve proceeds unrecorded — observability must
    # never down the serve it observes.
    boot = None
    try:
        boot = bootrecord.open_boot(
            bootrecord.record_path(values["home"]),
            entry="server", repo_root=paths.REPO_ROOT)
    except Exception as exc:  # noqa: BLE001 — see above
        print(f"scheduler: boot record not opened: {exc!r}",
              file=sys.stderr)
    server = make_server(engine, values, sources)
    server.start()
    if boot is not None:
        try:
            bootrecord.stamp_ready(
                bootrecord.record_path(values["home"]),
                boot["instance"],
                started_monotonic=started_monotonic)
        except Exception as exc:  # noqa: BLE001 — see above
            print(f"scheduler: boot record ready stamp "
                  f"failed: {exc!r}", file=sys.stderr)
    print(f"scheduler: serving on {values['host']}:{values['port']} "
          f"(home {values['home']}, tick {values['tick_secs']}s)", flush=True)
    try:
        _tick_loop(engine, values["tick_secs"])
    except KeyboardInterrupt:
        pass
    finally:
        engine.wait_idle(timeout=10)
        server.shutdown()
        server.server_close()
        engine.release_lock()
    return 0


if __name__ == "__main__":
    sys.exit(main())
