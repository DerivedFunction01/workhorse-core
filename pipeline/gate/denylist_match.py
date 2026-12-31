"""Denylist matching: the one home for the semantics.

A line matches when it contains a provisioned literal in any
case variant (casefold, both sides): the same leak at any case.
List parsing is here; a ``boundary:`` prefix marks the class."""

from __future__ import annotations

BOUNDARY_PREFIX = "boundary:"


class Literal(str):
    """A provisioned literal; boundary carries its class."""

    def __new__(cls, value, boundary=False):
        obj = super().__new__(cls, value)
        obj.boundary = boundary
        return obj


def parse_literals(lines) -> list[str]:
    """Provisioned literals from denylist file lines: a
    boundary-class entry's prefix is not part of it."""
    found = []
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if text.startswith(BOUNDARY_PREFIX):
            found.append(Literal(
                text[len(BOUNDARY_PREFIX):].strip(), boundary=True))
        else:
            found.append(Literal(text))
    return found


def _is_letter(char):
    return "a" <= char <= "z" or "A" <= char <= "Z"


def _boundary_match(folded, needle):
    """True when some occurrence of the needle in the folded
    line has a non-letter on both sides (edges count)."""
    start = 0
    while True:
        idx = folded.find(needle, start)
        if idx < 0:
            return False
        before = folded[idx - 1] if idx > 0 else ""
        after_at = idx + len(needle)
        after = folded[after_at] if after_at < len(folded) else ""
        if not _is_letter(before) and not _is_letter(after):
            return True
        start = idx + 1


def line_matches(line: str, literals: list[str]) -> bool:
    """True when the line contains any literal, in any case
    variant; a boundary-class literal convicts only where
    both neighbours of a match are non-letters."""
    folded = line.casefold()
    for literal in literals:
        needle = literal.casefold()
        if getattr(literal, "boundary", False):
            if _boundary_match(folded, needle):
                return True
        elif needle in folded:
            return True
    return False
