"""Tests read standing agents from a small fixture library, never from the repo's own agents/,
and the server module, when a test imports it, points at a scratch runs folder and database."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Set before anything imports server.app: it reads these once, at import.
_SCRATCH = Path(tempfile.mkdtemp(prefix="swarm-tests-"))
os.environ.setdefault("SWARM_RUNS", str(_SCRATCH / "runs"))
os.environ.setdefault("SWARM_DB", str(_SCRATCH / "runs" / "swarm.db"))
os.environ.setdefault("SWARM_SETTINGS", str(_SCRATCH / "runs" / "settings.json"))
os.environ.setdefault("SWARM_RECIPES", str(_SCRATCH / "recipes"))
# The kernel ships no library of its own (modules provide it); the server reads the fixture one.
os.environ.setdefault("SWARM_TEAMS", str(FIXTURES / "library" / "teams"))
os.environ.setdefault("SWARM_PROCESSES", str(FIXTURES / "library" / "processes"))
os.environ.setdefault("SWARM_LIBRARY", str(FIXTURES / "library" / "harnesses"))


@pytest.fixture(autouse=True)
def _fixture_agents(monkeypatch):
    monkeypatch.setenv("SWARM_AGENTS", str(FIXTURES / "agents"))


@pytest.fixture
def server(tmp_path, monkeypatch):
    """The server module with a fresh database, recipe library and schedule state per test."""
    from server import app as app_mod
    from server.db import Database
    from swarm.recipes import RecipeLibrary

    monkeypatch.setattr(app_mod, "db", Database(tmp_path / "swarm.db"))
    monkeypatch.setattr(app_mod, "recipes_lib", RecipeLibrary(tmp_path / "recipes"))
    monkeypatch.setattr(app_mod, "SCHEDULES_PATH", tmp_path / "schedules.json")
    monkeypatch.setattr(app_mod.settings, "schedules_enabled", True)
    monkeypatch.setattr(app_mod.settings, "timezone", "UTC")
    return app_mod
