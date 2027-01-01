"""Formation validation: the manifest's shape is priced
against the one catalog (config venue_shapes) in the
formation pass, with the catalog's real ids named in the
refusal - a nickname promoted out of notes dies where
the job is written, not at placement.
"""

import sys
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(VENUE))

from sync.runner.manifest_shape import catalog_shape_error, preflight_error  # noqa: E402

CFG = {"venue_shapes": {"local": [{"id": "local-compact", "label": "x", "target": "machine-a"}]}}


def test_a_catalogued_shape_passes():
    assert catalog_shape_error({"venue": "local", "shape": "local-compact"}, CFG) is None


def test_a_nickname_refuses_naming_the_real_ids():
    err = catalog_shape_error({"venue": "local", "shape": "local-nick"}, CFG)
    assert err is not None
    assert "local-nick" in err and "local-compact" in err


def test_a_missing_shape_refuses():
    assert catalog_shape_error({"venue": "local"}, CFG) is not None


def test_an_uncatalogued_kind_is_not_bound():
    assert catalog_shape_error({"venue": "colab", "shape": "anything"}, CFG) is None
    assert catalog_shape_error({"venue": "colab", "shape": "anything"}, {}) is None


def test_the_preflight_pass_composes_the_catalog_leg():
    err = preflight_error({"venue": "local", "shape": "local-nick"},
                          catalog_error=catalog_shape_error({"venue": "local", "shape": "local-nick"}, CFG))
    assert err is not None and "local-compact" in err
