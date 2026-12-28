"""The Outbox (inode, byte_offset) cursor and the
line-based parse_core_json: an external append parses
only the appended bytes, a torn tail line is served
once it completes — never early, never twice — and
noisy core stdout still yields its JSON object."""

import json
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
UI = REPO / "ui"

sys.path.insert(0, str(UI))


def _load(name: str, path: Path):
    import importlib.util
    spec = importlib.util.spec_from_loader(name, SourceFileLoader(name, str(path)))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


server = _load("ui_server_outbox_cursor", UI / "server.py")

TS = "2026-11-16T00:00:00+00:00"


def _event(seq, kind="run-terminal"):
    return {"seq": seq, "ts": TS, "kind": kind, "detail": {"n": seq}}


def test_partial_tail_line_is_served_once_completed(tmp_path):
    path = tmp_path / "ui-outbox.jsonl"
    path.write_text(json.dumps(_event(1)) + "\n")
    outbox = server.Outbox(path)
    assert outbox.after(0)[1] == 1
    # A writer mid-append: a torn line, no newline yet.
    whole = json.dumps(_event(2))
    with path.open("a") as fh:
        fh.write(whole[:10])
    events, last = outbox.after(0)
    assert [e["seq"] for e in events] == [1] and last == 1
    # The write completes; the event is served once.
    with path.open("a") as fh:
        fh.write(whole[10:] + "\n")
    events, last = outbox.after(0)
    assert [e["seq"] for e in events] == [1, 2] and last == 2
    events, last = outbox.after(0)
    assert [e["seq"] for e in events] == [1, 2] and last == 2


def test_cursor_tracks_a_long_journal_append(tmp_path):
    path = tmp_path / "ui-outbox.jsonl"
    seeded = [_event(i) for i in range(1, 2001)]
    path.write_text("".join(json.dumps(e) + "\n" for e in seeded))
    outbox = server.Outbox(path)
    assert outbox.after(0)[1] == 2000
    offset_before = outbox._offset
    line = json.dumps(_event(2001)) + "\n"
    with path.open("a") as fh:
        fh.write(line)
    events, last = outbox.after(2000)
    assert [e["seq"] for e in events] == [2001] and last == 2001
    assert outbox._offset == offset_before + len(line.encode())


def test_parse_core_json_noisy_stdout():
    parse = server.parse_core_json
    assert parse('{"a": 1}') == {"a": 1}
    assert parse("") is None
    assert parse("no json at all") is None
    # Log lines around a single-line result.
    assert parse('boot log line\n{"a": 1}\n') == {"a": 1}
    # A brace in a log line is not the result.
    assert parse('warn {unrelated: true} here\n{"a": 1}') == {"a": 1}
    # Trailing noise after the result line.
    assert parse('{"a": 1}\ncleanup done') == {"a": 1}
    # A pretty-printed result after a log line.
    assert parse('starting\n{\n  "a": 1\n}\n') == {"a": 1}
    # The LAST line-start object wins.
    assert parse('{"a": 1}\n{"b": 2}') == {"b": 2}
