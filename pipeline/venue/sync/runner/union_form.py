#!/usr/bin/env python3
"""The daemonize invocation's union form: an argv
predicate with no seam of its own, homed apart from
claims so the claims module stays inside its line
budget. The form's evidence is the invocation's own
argv — the same tokens dispatch.launch's parser
collects the union payload from."""


def union_form(args) -> bool:
    """Whether a daemonize invocation carries the union
    form: a --union or --check-path flag, with its value,
    among the invocation's own flags. The constituents are
    argv, not manifest state, so the argv is the only
    evidence — the same tokens dispatch.launch's parser
    collects the union payload from (and validates, before
    its daemonize branch reaches this pre-claim). The walk
    mirrors that pairing: a value-taking flag consumes the
    token after it, so a flag's name riding as another
    flag's value never reads as the form, and the tokens
    after the -- separator are the job's own argv, never
    the form's."""
    i = 0
    while i < len(args):
        token = args[i]
        if token == "--":
            return False
        if token in ("--union", "--check-path"):
            return i + 1 < len(args)
        if token in ("--resume", "--caller", "--session", "--envelope"):
            i += 2
        else:
            i += 1
    return False
