"""Funnel plant-resolution units (register C8): colab_bin()
resolves the durable workspace plant home ahead of the
per-user uv tool venv, and never resolves the removed
per-user shim. Every specimen runs against a fixture home:
the durable home is re-pointed by COLAB_PLANT_HOME and the
fixture HOME carries no per-user local dir at all unless
the specimen plants one, so its absence is simulated,
never real.
"""

import importlib.util
import os
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cli = load("cli_plant_resolution", "sync/cli.py")


def _plant(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return path


@pytest.fixture()
def fixture_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("COLAB_BIN", raising=False)
    plant_home = tmp_path / "plant"
    monkeypatch.setenv("COLAB_PLANT_HOME", str(plant_home))
    return home, plant_home


def test_durable_home_wins_with_local_absent(fixture_home):
    _home, plant_home = fixture_home
    durable = _plant(plant_home / "tools" / "google-colab-cli"
                     / "bin" / "colab")
    assert cli.colab_bin() == str(durable)


def test_durable_home_wins_over_local_venv(fixture_home):
    home, plant_home = fixture_home
    durable = _plant(plant_home / "tools" / "google-colab-cli"
                     / "bin" / "colab")
    _plant(home / ".local" / "share" / "uv" / "tools"
           / "google-colab-cli" / "bin" / "colab")
    assert cli.colab_bin() == str(durable)


def test_local_venv_is_the_fallback(fixture_home):
    home, _plant_home = fixture_home
    venv = _plant(home / ".local" / "share" / "uv" / "tools"
                  / "google-colab-cli" / "bin" / "colab")
    assert cli.colab_bin() == str(venv)


def test_shim_on_path_is_never_resolved(fixture_home, monkeypatch):
    home, _plant_home = fixture_home
    shim = _plant(home / ".local" / "bin" / "colab")
    monkeypatch.setenv("PATH", str(shim.parent))
    with pytest.raises(FileNotFoundError):
        cli.colab_bin()


def test_nothing_planted_raises(fixture_home, monkeypatch):
    _home, _plant_home = fixture_home
    monkeypatch.setenv("PATH", "")
    with pytest.raises(FileNotFoundError):
        cli.colab_bin()


def test_colab_bin_seam_still_wins(fixture_home, monkeypatch):
    _home, _plant_home = fixture_home
    monkeypatch.setenv("COLAB_BIN", "/fixture/fake-colab")
    assert cli.colab_bin() == "/fixture/fake-colab"
