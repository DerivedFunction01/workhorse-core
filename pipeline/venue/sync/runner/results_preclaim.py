#!/usr/bin/env python3
"""The daemonize pre-claim's registry composition: the
branch-pin resolution and the results-branch fire
verdict, settled into the one settled-string slot the
manifest preflight consumes. Homed apart from claims
"""


import os
import sys

from .entry_dispatch import _flag_value
from .manifest_shape import pin_resolution_error
from .results_form import results_fire_error
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
def results_preclaim_error(job, args, transport, *, repo):
    """The pre-claim's composed registry verdict: the
    pin resolution's refusal, or the results-branch
    fire verdict where the pin resolves, with the
    """
    # The registry seam is imported at call time, like
    # resolve_branch_ctx's: this module's standalone load
    # surface (the test suite's stub foundations) carries
    try:
        from .foundation import repo_registry
    except ImportError:
        repo_registry = None
    pin_err = None
    if repo_registry is not None:
        flag = _flag_value(args, "--caller")
        caller = (flag if flag is not None else job.get("caller")) or env.get("VENUE_CALLER")
        pin_err = pin_resolution_error(transport, repo=repo, repo_registry=repo_registry) or results_fire_error(job, caller, repo=repo, repo_registry=repo_registry)
    return pin_err
