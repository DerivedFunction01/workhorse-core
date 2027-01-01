"""The catalog keeper: the one file's entry for a node
priced against the node's own report - agreement,
label drift, a missing entry, and identity change.
"""

import sys
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(VENUE))

from sync.runner import catalog_keeper as ck  # noqa: E402

CFG = {"venue_shapes": {"local": [
    {"id": "local-compact", "label": "machine-a", "target": "machine-a"}]}}
REPORT = {"name": "machine-a", "host": "host-a", "distro": "debian"}


def test_agreement_is_no_drift():
    assert ck.catalog_drift(CFG, REPORT) is None


def test_a_label_off_the_nodes_name_is_drift():
    cfg = {"venue_shapes": {"local": [
        {"id": "local-compact", "label": "machine-nick", "target": "machine-a"}]}}
    drift = ck.catalog_drift(cfg, REPORT)
    assert drift is not None and "machine-nick" in drift["detail"]


def test_no_entry_naming_the_node_is_drift():
    drift = ck.catalog_drift({"venue_shapes": {"local": []}}, REPORT)
    assert drift is not None and "no catalog entry" in drift["detail"]


def test_identity_first_record_then_change():
    first = ck.identity_change(None, REPORT)
    assert first["changed"] is False
    assert ck.identity_change(first, REPORT) is None
    moved = ck.identity_change(first, {**REPORT, "distro": "ubuntu"})
    assert moved["changed"] is True and moved["previous"]["distro"] == "debian"
