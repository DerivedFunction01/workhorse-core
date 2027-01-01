"""The one environment home for this package: every
read and write of the process environment goes
through these verbs, nowhere else."""
from __future__ import annotations

import importlib.util
import os
import sys


def get(name, default=None):
    return os.environ.get(name, default)


def require(name):
    return os.environ[name]


def has(name):
    return name in os.environ


def mapping():
    return os.environ


def put(name, value):
    os.environ[name] = value


def unset(name):
    os.environ.pop(name, None)


def pop(name, default=None):
    return os.environ.pop(name, default)


def setdefault(name, value):
    return os.environ.setdefault(name, value)


def update(mapping_):
    os.environ.update(mapping_)


def load_sibling(name, filename):
    """Load a spine sibling module by file path - the
    leaf-load form the package's leaves share, for the
    sibling (tunables.py) that itself rides this one."""
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(os.path.dirname(os.path.abspath(__file__)), filename))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module
