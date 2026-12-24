#!/usr/bin/env python3
"""The local adapter's operator stop (contract stop_form
"tree-term"), carried in its own leaf so local_adapter.py
— at the file cap — stays a thin binding: the adapter
resolves the run's target and hands the act to the lease
core's local_venue.stop_run_tree, the tree-term act
itself (TERM, grace, KILL, re-read). The verdict is the
contract's stop shape; the record is untouched — the
core settles it from the verdict."""


def stop_run(adapter, rec: dict, target: dict | None = None) -> dict:
    """The LocalAdapter.stop_run body: resolve the target
    when the caller did not pass one, run the lease core's
    tree stop, and shape its reading as the contract
    verdict."""
    if target is None:
        target = adapter.resolve_target(rec)
    if target is None:
        return {"stopped": False, "form": "tree-term",
                "detail": "no local target resolves for this run"}
    verdict = adapter.venue.stop_run_tree(adapter.repo, rec, target=target)
    return {"stopped": bool(verdict.get("stopped")), "form": "tree-term",
            "detail": verdict.get("detail", ""), "pids": verdict.get("pids", []),
            "reading": verdict.get("reading")}
