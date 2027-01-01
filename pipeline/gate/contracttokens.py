#!/usr/bin/env python3
"""Contract-token census component: the provisioned
programme contract tokens over tracked code. A
programme's complex binds in tracked code through its
contract tokens: env-var prefixes, machinery input
names, state-home paths. Those are specific strings,
convictable mechanically, where the programme's public
name is not. A missing plant is an error, never a skip.
"""
import os
import sys

try:
    from . import denylist_match
    from . import env as env_home
    from . import portability
except ImportError:  # standalone script use
    import denylist_match
    import env as env_home
    import portability

ENV_VAR = "STARTER_CONTRACT_TOKENS_FILE"
PLANT_NAME = "contract-tokens.txt"
LAYER_NAME = "contract-tokens.repo.txt"

# The named line both gate surfaces print when the leg
# finds no token plant provisioned: an error, never a
# skip.
TOKENS_REQUIRED_LINE = (
    "contract-tokens: ERROR - required but not "
    "provisioned; contract-token leg cannot run")


def _is_alnum(char):
    return "a" <= char <= "z" or "0" <= char <= "9"


def _token_hit(folded, needle):
    """True when some occurrence of the needle in the
    folded line is delimited. The neighbour on a side
    must not be an ASCII letter or digit, unless the
    token's own edge on that side is not alphanumeric
    either: a token ending in a non-alphanumeric (an
    env prefix's trailing underscore, a path's slash)
    carries its own delimiter, so what follows it is
    the token's continuation, not a longer identifier.
    A token ending in an alphanumeric that stands as a
    strict prefix of a longer identifier (the needle
    followed by a letter or digit) never convicts."""
    start = 0
    while True:
        idx = folded.find(needle, start)
        if idx < 0:
            return False
        before_ok = idx == 0 \
            or not _is_alnum(folded[idx - 1]) \
            or not _is_alnum(needle[0])
        end = idx + len(needle)
        after_ok = end == len(folded) \
            or not _is_alnum(folded[end]) \
            or not _is_alnum(needle[-1])
        if before_ok and after_ok:
            return True
        start = idx + 1


def token_matches(line, tokens):
    """True when the line carries any provisioned
    token, in any case variant (casefold, both sides),
    delimited as _token_hit states."""
    folded = line.casefold()
    for token in tokens:
        if token and _token_hit(folded, token.casefold()):
            return True
    return False


def _with_layer(ground):
    """The ground plus its repo layer, when one is
    provisioned beside it (contract-tokens.repo.txt in
    the ground's own directory)."""
    layer = os.path.join(os.path.dirname(ground),
                         LAYER_NAME)
    if os.path.isfile(layer):
        return [ground, layer]
    return [ground]


def _token_paths(root):
    """(paths, notice) — the layered provisioning form,
    resolved the denylist's way: the env-named ground
    wins (set-but-unreadable never falls through); else
    the repo home under pipeline/platform/state/."""
    env = env_home.get(ENV_VAR)
    if env:
        if os.path.isfile(env):
            return _with_layer(env), None
        return None, (
            "contract-tokens: NOTICE - "
            "STARTER_CONTRACT_TOKENS_FILE is set but "
            "unreadable; contract-token leg cannot run")
    here = os.path.abspath(str(root))
    while True:
        if os.path.exists(os.path.join(here, ".git")):
            candidate = os.path.join(
                here, "pipeline", "platform", "state",
                PLANT_NAME)
            if os.path.isfile(candidate):
                return _with_layer(candidate), None
            break
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return None, (
        "contract-tokens: NOTICE - no token plant "
        "provisioned (env STARTER_CONTRACT_TOKENS_FILE "
        "or pipeline/platform/state/contract-tokens.txt); "
        "contract-token leg cannot run")


def _tokens(root):
    """(tokens, provisioned) — the provisioned token
    plant's tokens, ground plus repo layer."""
    paths, _notice = _token_paths(root)
    if paths is None:
        return None, False
    tokens = []
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            tokens += denylist_match.parse_literals(fh)
    return tokens, True


def evaluate(tokens, entries):
    """(rows, failures, scanned) — contract-token rows
    over tracked entries: (relpath, lines or None when
    the file's text is unreadable)."""
    rows = []
    failures = []
    for relpath, lines in entries:
        if lines is None:
            continue
        for lineno, line in enumerate(lines, start=1):
            if token_matches(line, tokens):
                row = (relpath, lineno,
                       "contract-token/tracked-token",
                       None)
                rows.append(row)
                failures.append(row)
    rows.sort()
    failures.sort()
    return rows, failures, len(entries)


def render(rows, failures, scanned=None):
    lines = []
    for where, lineno, kind, _declared in rows:
        if kind == "contract-tokens-unprovisioned":
            lines.append(TOKENS_REQUIRED_LINE)
        else:
            lines.append(
                f"CONTRACT-TOKENS: {where}:{lineno}: "
                f"programme contract token in tracked "
                f"code (content withheld)")
    if failures:
        lines.append(
            f"contract-tokens: {len(failures)} "
            f"finding(s) in tracked code")
    elif scanned is not None:
        lines.append(
            f"contract-tokens: ok ({scanned} "
            f"file(s) scanned, no findings)")
    else:
        lines.append("contract-tokens: ok")
    return lines


def scan(root, repo_root):
    tokens, provisioned = _tokens(repo_root)
    if not provisioned:
        row = ("contract-tokens", 0,
               "contract-tokens-unprovisioned", None)
        return [row], [row], 0
    paths, _notice = _token_paths(repo_root)
    plant_reals = {os.path.realpath(path) for path in paths}
    entries = []
    for relpath in portability._tracked_files(
            str(repo_root)):
        full = os.path.join(str(repo_root), relpath)
        if os.path.realpath(full) in plant_reals:
            continue
        entries.append(
            (relpath, portability._read_lines(full)))
    return evaluate(tokens, entries)


def main(argv):
    root = os.getcwd()
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--root" and args:
            root = os.path.abspath(args.pop(0))
        else:
            print("usage: contracttokens.py "
                  "[--root DIR]", file=sys.stderr)
            return 2
    rows, failures, scanned = scan(root, root)
    for line in render(rows, failures, scanned):
        print(line)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
