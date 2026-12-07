"""The exclusion tracer's freshness stage agrees with search_work.

Real case (Dec 7 2026): tracing Brian's open strong-rated rows reported 14 of
21 as hidden by "anchored age older than 30d window" (Veracyte Sr. Manager,
Data Engineering posted 77 days earlier; HighLevel Sr. Engineering Manager -
Data Platform posted Sep 22). search_work showed them all: a pull within the
window still listed them (freshness basis "listed"). The tracer's
anchored_freshness stage read only the posted date and ignored the still-open
evidence in app.services.freshness, so the diagnostic contradicted the board.

Rule under test: the tracer's anchored_freshness stage uses the same
freshness_basis choke point as search_work, including the rule that an
explicit posted window only counts the posted date.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT / "backend"), str(ROOT / "src")):
    if _p in sys.path:
        sys.path.remove(_p)
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(1, str(ROOT / "src"))

ROLES = ["Senior Manager, Data Engineering", "Engineering Manager, Data Platform"]


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _days_ago(days: float) -> datetime:
    return _now() - timedelta(days=days)


def _posted(days: float) -> str:
    return (_now() - timedelta(days=days)).date().isoformat()


def _trace(row: dict, *, explicit: bool = False):
    from app.services import exclusion_trace as et

    results = et.trace_exclusion(
        None,
        row=row,
        filters={"roles": ROLES, "posted_within_days": 30, "freshness_explicit": explicit},
        lane="work",
    )
    return {r.stage: r for r in results}


def _still_listed_row() -> dict:
    # Veracyte shape: posted 77 days ago, seen in today's pull, link alive.
    return {
        "title": "Sr. Manager, Data Engineering",
        "company": "Veracyte",
        "location": "Remote",
        "date_posted": _posted(77),
        "date_confidence": "exact",
        "date_found": _days_ago(10),
        "last_seen_at": _days_ago(0.1),
        "url_status": "alive",
        "last_checked_at": _days_ago(0.1),
    }


def test_still_listed_row_passes_saved_default_window():
    stages = _trace(_still_listed_row())
    assert stages["anchored_freshness"].passed, stages["anchored_freshness"].reason


def test_explicit_posted_window_still_drops_old_posting():
    stages = _trace(_still_listed_row(), explicit=True)
    assert not stages["anchored_freshness"].passed


def test_recently_updated_posting_passes():
    row = _still_listed_row()
    row.update(last_seen_at=_days_ago(60), url_status="unknown", last_checked_at=None,
               date_updated=_posted(5))
    stages = _trace(row)
    assert stages["anchored_freshness"].passed, stages["anchored_freshness"].reason


def test_old_posting_with_no_open_evidence_is_stale():
    row = _still_listed_row()
    row.update(last_seen_at=_days_ago(60), url_status="unknown", last_checked_at=None)
    stages = _trace(row)
    assert not stages["anchored_freshness"].passed


def test_verified_open_link_passes():
    row = _still_listed_row()
    row.update(last_seen_at=_days_ago(60), url_status="alive", last_checked_at=_days_ago(2))
    stages = _trace(row)
    assert stages["anchored_freshness"].passed, stages["anchored_freshness"].reason


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"last_seen_at": None},
        {"last_seen_at": None, "url_status": "unknown"},
        {"date_posted": None},
        {"date_posted": "not a date"},
        {"date_posted": None, "date_found": None},
        {"date_updated": "2020-01-01"},
    ],
)
def test_trace_agrees_with_freshness_basis(overrides):
    from types import SimpleNamespace

    from app.services.freshness import _source_age_days, freshness_basis

    row = _still_listed_row()
    row.update(overrides)
    stages = _trace(row)
    as_record = SimpleNamespace(
        date_posted=row.get("date_posted"),
        date_found=row.get("date_found"),
        date_updated=row.get("date_updated"),
        last_seen_at=row.get("last_seen_at"),
        url_status=row.get("url_status"),
        last_checked_at=row.get("last_checked_at"),
    )
    basis = freshness_basis(as_record, 30)
    age = _source_age_days(row.get("date_posted"), row.get("date_found"))
    expected_visible = basis is not None or age is None
    assert stages["anchored_freshness"].passed is expected_visible, (
        overrides, basis, age, stages["anchored_freshness"].reason,
    )
