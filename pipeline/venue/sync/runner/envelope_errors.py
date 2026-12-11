#!/usr/bin/env python3
"""The envelope (grouped) form's declaration verdicts for
dispatch: the results and payload legs a grouped fire
refuses, in the solo forms' own error vocabulary. Leafed
out of dispatch.py along the envelope-verdict seam.
"""

from .payload_clone import parse_payload_sources, payload_error
from .results_form import parse_results, results_error


def envelope_results_error(job) -> "str | None":
    """The envelope form's results verdict: the declaration's
    shape verdict, and a named refusal of any declaration
    itself — the grouped form's results leg is not built, so
    a results declaration rides a solo fire, never an
    envelope one whose record would carry no stamp."""
    err = results_error(job)
    if err is not None:
        return err
    if parse_results(job) is not None:
        return "manifest results: the envelope (grouped) form's results leg is not built — a results declaration rides a solo fire"
    return None


def envelope_payload_error(job) -> "str | None":
    """The envelope form's payload verdict, in the results
    verdict's form: the declaration's shape verdict, and a
    named refusal of any declaration itself — the grouped
    form stages its members' legs through the staging seam,
    where no clone drive stands, so a payload declaration
    rides a solo fire, never an envelope one."""
    err = payload_error(job)
    if err is not None:
        return err
    if parse_payload_sources(job):
        return "manifest payload: the envelope (grouped) form's clone leg is not built — a payload declaration rides a solo fire"
    return None
