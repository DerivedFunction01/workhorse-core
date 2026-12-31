"""The store seam: services depend on this only. State is one JSON-shaped dict:
handlers, items, presence, waits, rules, log. The file-backed store is the migrated
AttentionStateStore; saves ride the unified writer (contract 15). This module keeps
the seam's names (Store, MemoryStore, JsonFileStore, empty_state, backfill) over it."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Protocol

from attention.infra.attstore import AttentionStateStore
from attention.infra.attstore import backfill as _backfill
from attention.infra.attstore import empty_state as _empty_state


def empty_state() -> dict:
    return _empty_state()


def backfill(state: dict) -> dict:
    return _backfill(state)


class Store(Protocol):
    def load_state(self) -> dict: ...

    def save_state(self, state: dict) -> None: ...


class MemoryStore:
    """In-memory store for demos and tests."""

    def __init__(self, state: dict | None = None) -> None:
        self._state = copy.deepcopy(state) if state is not None else empty_state()

    def load_state(self) -> dict:
        return copy.deepcopy(self._state)

    def save_state(self, state: dict) -> None:
        self._state = copy.deepcopy(state)


class JsonFileStore:
    """The migrated file store at one explicit path."""

    def __init__(self, path: Path) -> None:
        self._store = AttentionStateStore(Path(path))

    def load_state(self) -> dict:
        return self._store.load_state()

    def save_state(self, state: dict) -> None:
        self._store.save_state(state)
