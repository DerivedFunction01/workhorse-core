#!/usr/bin/env python3
"""Create this package's virtualenv: a thin caller over the gate's venv bootstrap
(pipeline/gate/venvbuild.py). The venv lives at var/venv. CPython 3, built by uv,
falling back to python3 -m venv and pip when uv is absent. The one pinned dependency
is ruff; code and suite are stdlib-only. Usage: python3 init_venv.py [--recreate]"""

import importlib.util
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "attention_paths", Path(__file__).resolve().parent / "paths.py"
)
_paths = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_paths)

ROOT = _paths.PACKAGE_ROOT
_PIPELINE_ROOT = _paths.PIPELINE_ROOT
if str(_PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(_PIPELINE_ROOT))

from gate.venvbuild import VenvConfig, build_venv  # noqa: E402

_DECL = {
    "name": "init_venv",
    "summary": "Create this package's virtualenv and install its pinned toolchain.",
    "flags": {"recreate": {"help": "rebuild the venv from scratch"}},
}


def _load_uargv():
    """The unified argv module (pipeline/platform/
    argv.py), loaded by path — the tree's cross-package
    form for the platform home."""
    spec = importlib.util.spec_from_file_location(
        "pipeline_platform_argv", _PIPELINE_ROOT / "platform" / "argv.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    uargv = _load_uargv()
    try:
        parsed = uargv.parse(_DECL, sys.argv[1:])
    except uargv.UsageError as exc:
        print(f"init_venv: {exc}", file=sys.stderr)
        print(uargv.help_text(_DECL), file=sys.stderr, end="")
        return 2
    if "help" in parsed:
        print(parsed["help"], end="")
        return 0
    config = VenvConfig(
        root=ROOT,
        venv_dir=ROOT / "var" / "venv",
        python_spec="3.12",
        requirements=ROOT / "requirements.txt",
        fallback=True,
    )
    return build_venv(config, recreate=parsed["flags"]["recreate"])


if __name__ == "__main__":
    raise SystemExit(main())
