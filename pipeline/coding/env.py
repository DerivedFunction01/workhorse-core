"""The coding leg's environment home: every read and
write of the process environment in this leg goes
through these verbs, nowhere else (the package
pattern, pipeline/env.py)."""
from __future__ import annotations

import os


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
