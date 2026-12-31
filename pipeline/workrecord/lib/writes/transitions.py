"""The timing ledger's transition block: the one append-transition helper every file-todo writer calls. A todo file carries its ledger in a `## Transitions` body block, one line per mutation: a `transition: ` prefix plus a JSON object {at, actor, verb, field, old, new}. JSON keeps free-text values single-line and parseable without an
escaping dialect. `at` is a full ISO instant (the front-matter `updated:` stamp is date-only, so durations derive from these lines). This module is the block's one home: the line format, the block predicates, and `append_transition`, a pure content transformation that each writer folds into its existing single write, so a transition
and its mutation land together. A writer records the caller identity it was given; file writers receive none today, so actor=None is passed and the verb's own name is recorded rather than an invented identity. A move whose caller knows the acting worktree records it as an extra `worktree` key, present only on lines whose writer
supplied one; actor and worktree stay independent (N editors over M worktrees). A backfilled transition (reconstructed from external evidence) carries `backfilled: true` and a `source` naming the record the instant derives from, the marked form lib/plans/timing.py reads; only the one-shot backfill emits it.
"""

import json

from ..util import now_iso

TRANSITIONS_HEADER = "## Transitions"
TRANSITION_PREFIX = "transition: "


def transition_line(*, verb, field=None, old=None,
                    new=None, actor=None, at=None,
                    worktree=None, backfilled=False,
                    source=None) -> str:
    """One transition line in the block's format."""
    record = {
        "at": at or now_iso(),
        "actor": actor if actor is not None else verb,
        "verb": verb,
        "field": field,
        "old": old,
        "new": new,
    }
    if backfilled:
        record["backfilled"] = True
    if source is not None:
        record["source"] = source
    if worktree is not None:
        record["worktree"] = worktree
    return TRANSITION_PREFIX + json.dumps(
        record, ensure_ascii=False)


def parse_transition(line: str):
    """One transition line → its record dict, or None when the line is not a transition line (or carries a malformed record - read-side honesty, never a guess).
    """
    if not is_transition_line(line):
        return None
    try:
        record = json.loads(line[len(TRANSITION_PREFIX):])
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def is_transition_line(line: str) -> bool:
    return line.startswith(TRANSITION_PREFIX)


def is_block_line(line: str) -> bool:
    """The lines the transitions block is made of — the
    set every other writer must preserve verbatim and
    never rewrite."""
    return line.strip() == TRANSITIONS_HEADER \
        or is_transition_line(line)


def block_lines(text: str) -> list:
    """A text's transition lines, in order (the block's payload without its header) - the carry-over form for a writer that regenerates its file wholesale (the bundle
    contract) and must not lose the ledger it already carries.
    """
    return [ln for ln in (text or "").split("\n")
            if is_transition_line(ln)]


def transitions_in(text: str) -> list:
    """Every parsed transition record in a body or file
    text, in file order."""
    out = []
    for line in (text or "").split("\n"):
        record = parse_transition(line)
        if record is not None:
            out.append(record)
    return out


def append_transition_line(body: str, line: str) -> str:
    """Body text with one already-formatted transition line appended into its transitions block: inside the existing block when the body carries one (after its last
    transition line, wherever the block sits), else as a new block at the body's end.
    """
    text = (body or "").strip("\n")
    lines = text.split("\n") if text else []
    header_at = None
    for i, existing in enumerate(lines):
        if existing.strip() == TRANSITIONS_HEADER:
            header_at = i
            break
    if header_at is None:
        if lines:
            lines += ["", TRANSITIONS_HEADER, "", line]
        else:
            lines = [TRANSITIONS_HEADER, "", line]
        return "\n".join(lines)
    insert_at = header_at + 1
    j = header_at + 1
    while j < len(lines):
        if is_transition_line(lines[j]):
            insert_at = j + 1
            j += 1
        elif lines[j].strip() == "" and insert_at == j:
            j += 1
        else:
            break
    if insert_at == header_at + 1:
        lines.insert(header_at + 1, "")
        insert_at = header_at + 2
    lines.insert(insert_at, line)
    return "\n".join(lines)


def append_transition(body: str, *, verb, field=None,
                      old=None, new=None, actor=None,
                      at=None, worktree=None,
                      backfilled=False, source=None) -> str:
    """THE helper: body text + one transition → body text with the transition appended, in the block. Pure - no I/O; the caller folds the result into its own single
    write.
    """
    return append_transition_line(
        body,
        transition_line(verb=verb, field=field, old=old,
                        new=new, actor=actor, at=at,
                        worktree=worktree,
                        backfilled=backfilled, source=source))
