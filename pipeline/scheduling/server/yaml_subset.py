"""The registry's strict YAML subset (spec Q1).

Entries are hand-edited for years, so the format is YAML —
but the stdlib has no YAML parser, so this module carries
a small strict one limited to the schema's flat shapes:
nested maps by two-space indentation, lists of scalars
(`- item` lines or a flow `[a, b]`), and scalar values
(bare, single- or double-quoted, integers, booleans,
null). A mapping key stands bare (ended at the first
colon) or quoted — a quoted key may carry a colon of its
own, the form a lane caller (program:lane) is keyed by.
Anything outside the subset is an error, never a guess.
"""
import re


class EntryError(Exception):
    """One entry file is invalid; carries the file name."""


# ---------------------------------------------------------------- parser

class _Line:
    __slots__ = ("indent", "text", "no")

    def __init__(self, indent, text, no):
        self.indent, self.text, self.no = indent, text, no


def _strip_comment(text):
    out, quote = [], None
    for i, ch in enumerate(text):
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            out.append(ch)
        elif ch == "#" and (i == 0 or text[i - 1] in " \t"):
            break
        else:
            out.append(ch)
    return "".join(out).rstrip()


def _scalar(text, where):
    text = text.strip()
    if text == "" or text in ("null", "~"):
        return None
    if text.startswith("["):
        if not text.endswith("]"):
            raise EntryError(f"{where}: malformed flow list")
        inner = text[1:-1].strip()
        if inner == "":
            return []
        return [_scalar(part, where) for part in inner.split(",")]
    if len(text) >= 2 and text[0] == "'" and text[-1] == "'":
        return text[1:-1].replace("''", "'")
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        body = text[1:-1]
        return body.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
    if text in ("true", "false"):
        return text == "true"
    try:
        return int(text)
    except ValueError:
        return text


def _split_key(text, where, line_no):
    """(key, rest) for one mapping line. A bare key ends
    at the first colon; a quoted key ends at its closing
    quote and the colon follows it — the form a key
    carrying a colon of its own must take (a lane caller
    in the caller registry's program:lane grammar,
    routed exactly by the restart-reconcile owners
    config)."""
    if text[:1] in ("'", '"'):
        quote = text[0]
        i = 1
        while i < len(text):
            if text[i] == quote:
                if quote == "'" and text[i + 1 : i + 2] == "'":
                    i += 2
                    continue
                if quote == '"' and text[i - 1] == "\\":
                    i += 1
                    continue
                break
            i += 1
        else:
            raise EntryError(
                f"{where}: line {line_no}: unterminated quoted key")
        after = text[i + 1 :].lstrip()
        if not after.startswith(":"):
            raise EntryError(
                f"{where}: line {line_no}: expected 'key: value'")
        return _scalar(text[: i + 1], where), after[1:]
    if ":" not in text:
        raise EntryError(
            f"{where}: line {line_no}: expected 'key: value'")
    key, _, rest = text.partition(":")
    return key.strip(), rest


def _parse_block(lines, pos, indent, where):
    """Parse one block starting at lines[pos] with the given indent.
    Returns (value, next_pos)."""
    if pos >= len(lines):
        return None, pos
    first = lines[pos]
    if first.indent != indent:
        raise EntryError(f"{where}: line {first.no}: unexpected indentation")
    if first.text.startswith("- ") or first.text == "-":
        items = []
        while pos < len(lines) and lines[pos].indent == indent and (
            lines[pos].text.startswith("- ") or lines[pos].text == "-"
        ):
            line = lines[pos]
            rest = line.text[1:].strip()
            if rest == "":
                raise EntryError(f"{where}: line {line.no}: empty list item (scalar lists only)")
            if ":" in rest and not rest.startswith(("'", '"', "[")):
                raise EntryError(f"{where}: line {line.no}: lists of maps are outside the subset")
            items.append(_scalar(rest, where))
            pos += 1
            if pos < len(lines) and lines[pos].indent > indent:
                raise EntryError(f"{where}: line {lines[pos].no}: nested block under a scalar list item")
        return items, pos
    mapping = {}
    while pos < len(lines) and lines[pos].indent == indent and not lines[pos].text.startswith("- "):
        line = lines[pos]
        key, rest = _split_key(line.text, where, line.no)
        if not key or key in mapping:
            raise EntryError(f"{where}: line {line.no}: bad or duplicate key {key!r}")
        rest = rest.strip()
        pos += 1
        if rest:
            mapping[key] = _scalar(rest, where)
        elif pos < len(lines) and lines[pos].indent > indent:
            mapping[key], pos = _parse_block(lines, pos, lines[pos].indent, where)
        else:
            mapping[key] = None
    return mapping, pos


def parse_yaml(text, where="<entry>"):
    lines = []
    for no, raw in enumerate(text.splitlines(), 1):
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise EntryError(f"{where}: line {no}: tabs are not indentation")
        stripped = _strip_comment(raw)
        if stripped.strip() == "":
            continue
        indent = len(stripped) - len(stripped.lstrip(" "))
        if indent % 2:
            raise EntryError(f"{where}: line {no}: indentation must be two-space steps")
        lines.append(_Line(indent, stripped.strip(), no))
    if not lines:
        raise EntryError(f"{where}: empty entry")
    value, pos = _parse_block(lines, 0, lines[0].indent, where)
    if pos != len(lines):
        raise EntryError(f"{where}: line {lines[pos].no}: trailing content outside the document")
    if not isinstance(value, dict):
        raise EntryError(f"{where}: an entry is one map, not a list or scalar")
    return value


# ---------------------------------------------------------------- entry
