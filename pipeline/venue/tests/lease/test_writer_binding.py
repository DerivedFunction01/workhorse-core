"""The writer seam's per-node binding: a node declaring
writer_binding "local" in its venue config writes through
the writer's protocol in-process even with the ops client
standing; an undeclared node keeps the performed binding.
"""

import importlib.util
import json
import sys
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent.parent
_spec = importlib.util.spec_from_file_location(
    "venue_paths_for_writerbind", VENUE / "paths.py")
_paths = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_paths)


def _foundation(tree: Path):
    sync = tree / "pipeline" / "venue" / "sync"
    sys.path.insert(0, str(tree / "pipeline" / "venue"))
    try:
        spec = importlib.util.spec_from_file_location(
            "lease_core_foundation_wb", sync / "lease" / "core" / "foundation.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.pop(0)


def _tree(tmp_path: Path, binding):
    import shutil
    tree = tmp_path / "tree"
    core = tree / "pipeline" / "venue" / "sync" / "lease" / "core"
    core.mkdir(parents=True)
    shutil.copy(VENUE / "paths.py", tree / "pipeline" / "venue" / "paths.py")
    shutil.copy(VENUE / "env.py", tree / "pipeline" / "venue" / "env.py")
    shutil.copy(VENUE / "sync" / "lease" / "core" / "foundation.py", core / "foundation.py")
    platform = tree / "pipeline" / "platform"
    platform.mkdir(parents=True)
    for src in (VENUE.parent / "platform").glob("*.py"):
        shutil.copy(src, platform / src.name)
    cfg_dir = tree / "pipeline" / "venue" / "config"
    cfg_dir.mkdir(parents=True)
    cfg = {"enabled": True}
    if binding is not None:
        cfg["writer_binding"] = binding
    (cfg_dir / "lease.json").write_text(json.dumps(cfg))
    return tree


def test_declared_local_writes_in_process(tmp_path):
    tree = _tree(tmp_path, "local")
    mod = _foundation(tree)
    assert mod.WRITER_BINDING == "local"
    target = tmp_path / "out" / "state.json"
    mod.staged_write(target, b"planted")
    assert target.read_bytes() == b"planted"


def test_undeclared_keeps_the_performed_binding(tmp_path):
    tree = _tree(tmp_path, None)
    mod = _foundation(tree)
    assert mod.WRITER_BINDING == "ops"
