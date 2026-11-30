"""Pytest fixtures for the questboard test suite.

Centralises test isolation so individual modules don't have to worry about
side-effects bleeding between runs (e.g. on-disk caches).
"""
from __future__ import annotations


import sys
from pathlib import Path

# Tests import repo-level packages ("scripts.x", "tests.y") by name. Under
# `python -m pytest` the cwd is on sys.path so this works by accident; under
# bare `pytest` (CI) it only works if an earlier test happened to insert it.
# Put the repo root first so import order never decides a test's fate.
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import importlib
import os

import pytest


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path, monkeypatch):
    """Point JOB_FINDER_DATA_DIR at a per-test temp directory.

    Several library code paths persist artifacts to the data dir:
    - ``expand_roles_with_ai`` writes ``expanded_roles_<profile>_<hash>.json``
    - SQLite tables when not using an explicit in-memory engine
    Without isolation, one test's cache can mask another's mocked LLM
    response and produce confusing failures.
    """
    monkeypatch.setenv("JOB_FINDER_DATA_DIR", str(tmp_path))
    yield
    # tmp_path is auto-cleaned by pytest; nothing further to do.


@pytest.fixture(autouse=True)
def _no_host_pacing_waits(monkeypatch):
    """Per-host request spacing is wall-clock time; the suite never waits it out.

    Pacing tests build their own HostPacer with an explicit spacing.
    """
    try:
        pacing = importlib.import_module("job_finder.host_pacing")
    except ModuleNotFoundError:
        yield
        return
    monkeypatch.setattr(pacing, "HOST_SPACING_SECONDS", 0.0)
    yield


@pytest.fixture(autouse=True)
def _no_background_scheduler(monkeypatch):
    """No test may ever fire a real board sweep.

    The backend lifespan starts the board scheduler by default; a
    TestClient context would otherwise arm a loop that sweeps live
    sources. Scheduler tests opt back in explicitly.
    """
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")


@pytest.fixture(autouse=True)
def _no_live_board_name_probes(request, tmp_path, monkeypatch):
    """Unresolved board companies get probed on each ATS; no test may hit those hosts.

    The stub answers None (no status), so nothing is remembered. Tests that want
    an answer patch probe_status themselves. test_board_probe exercises the real
    probe_status over mocked HTTP, so it keeps it. The ATS cache dir moves to a
    temp dir so a found board never lands in the source tree's dev cache.
    """
    from job_finder.tools.scrapers import _ats_discovery, _board_probe

    monkeypatch.setattr(_ats_discovery, "_CACHE_DIR", tmp_path / "ats-cache")
    if request.module.__name__.rsplit(".", 1)[-1] != "test_board_probe":
        monkeypatch.setattr(_board_probe, "probe_status", lambda host: lambda slug: None)
    yield


@pytest.fixture(autouse=True)
def _isolated_company_catalog(tmp_path, monkeypatch):
    """Each test starts with an empty company catalog.

    The catalog path is fixed at import, so without this every test shared one
    file, and a funding stage one test's Getro rows taught the catalog could
    reach another test's rows through fill_funding_from_text.
    """
    from job_finder import company_taxonomy

    monkeypatch.setattr(company_taxonomy, "_CACHE_PATH", tmp_path / "company_catalog.json")
    monkeypatch.setattr(company_taxonomy, "_CATALOG_CACHE_PATH", "")
