"""The suite's one module loader.
Every test module that needs a repo module by path loads it
through here instead of repeating the SourceFileLoader /
"""

import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parent.parent.parent


def load_module(name, path, *, register=False, search_locations=None):
    path = Path(path)
    if path.suffix == ".py":
        spec = importlib.util.spec_from_file_location(
            name, path, submodule_search_locations=search_locations)
    else:
        spec = importlib.util.spec_from_loader(
            name, SourceFileLoader(name, str(path)))
    module = importlib.util.module_from_spec(spec)
    if register:
        sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def evict_package(pkg: str) -> None:
    """Drop a stub package and every submodule loaded under
    it from sys.modules: a loader that re-registers its stub
    """
    for name in [k for k in sys.modules if k == pkg or k.startswith(pkg + ".")]:
        del sys.modules[name]


def load_lease(name="lease", *, register=True):
    """The lease package (sync/lease/__init__.py) under `name`."""
    package = CHECKOUT / "sync" / "lease"
    return load_module(name, package / "__init__.py", register=register,
                       search_locations=[str(package)])
