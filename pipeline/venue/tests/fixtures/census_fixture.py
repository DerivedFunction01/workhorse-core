"""The CLI census state file as a test fixture: production
reads the session census from that file, so a fake session
world stands only when the file carries it."""

import json
from pathlib import Path


def census_path(home=None) -> Path:
    base = Path(home) if home is not None else Path.home()
    return base / ".config" / "colab-cli" / "sessions.json"


def plant_census(names=(), home=None):
    """Write the census file carrying the given sessions:
    an iterable of names, or a name -> endpoint map."""
    if isinstance(names, dict):
        items = names.items()
    else:
        items = [(name, None) for name in names]
    entries = {}
    for name, endpoint in items:
        entries[name] = {"endpoint": endpoint or "https://m-hm-fake.prod.r.tunnel.invalid"}
    path = census_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries))
    return path


def sync_census(names, home=None):
    """Merge a session world into the census file as it stands:
    surviving names keep their data, gone names drop out."""
    path = census_path(home)
    try:
        entries = json.loads(path.read_text())
    except (OSError, ValueError):
        entries = {}
    if not isinstance(entries, dict):
        entries = {}
    wanted = set(names)
    merged = {name: entries[name] for name in wanted if name in entries}
    for name in wanted:
        if name not in merged:
            merged[name] = {"endpoint": "https://m-hm-fake.prod.r.tunnel.invalid"}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(merged))
    return path


def remove_census(home=None):
    """No census file at all: the census reads unreadable
    (unknown, never absent)."""
    census_path(home).unlink(missing_ok=True)


def damage_census(home=None, content=b""):
    """A census file that exists but does not parse: the
    binding reads damaged."""
    path = census_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path
