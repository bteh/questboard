"""A title that joins two disciplines with "and" / "&" stays in lane when one
of them is the saved role's.

Real case (Dec 7 2026): AllTrails posted "Manager, Data Engineering and
Applied Data Science" (Lever) and the same job as "Data Science & Engineering
Manager" (BuiltIn), remote US, $170-215k, still open. Brian's saved roles
include "Manager, Data Engineering" and "Data Engineering Manager", but the
lane dropped both titles: "science" is an occupation conflict word (it keeps
plain data science roles off a data engineering board), and nothing licensed
it here, so the whole title was treated as a data science job.

Rule under test: an occupation conflict word is excused when it sits in a
coordinated discipline phrase ("X and Y", "X & Y") and the title still names
the saved role's whole discipline once the conflict words are set aside. A
conflict word that is the title's only discipline still excludes it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT / "backend"), str(ROOT / "src")):
    if _p in sys.path:
        sys.path.remove(_p)
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(1, str(ROOT / "src"))

# Brian's saved roles on Dec 7 2026.
SAVED_ROLES = [
    "Data Engineering Manager",
    "Senior Data Engineering Manager",
    "Manager, Data Platform",
    "Analytics Engineering Manager",
    "Manager, Data Products",
    "Engineering Manager, Data Infrastructure",
    "Manager, AI Data Enablement",
    "Lead Data Engineer",
    "Staff Data Engineer",
    "Senior Data Engineer",
    "Manager, Data Engineering",
    "Senior Manager, Data Engineering",
    "Engineering Manager, Data Platform",
    "Engineering Manager, Data",
]

JOINT_ROLE_TITLES = [
    # AllTrails, Lever copy (Dec 7 2026).
    "Manager, Data Engineering and Applied Data Science",
    # AllTrails, BuiltIn copy of the same job.
    "Data Science & Engineering Manager",
]

# Must stay out: data science is the whole discipline, or the coordination
# never touches the saved role's discipline.
STILL_OUT_TITLES = [
    # Pinterest (Dec 4 2026).
    "Data Science Manager II, Content",
    # Airbnb (Dec 3 2026): the "&" joins team words, not disciplines.
    "Manager, Data Science - Marketplace Intelligence & Forecasting",
    # Upstart (Oct 22 2026).
    "Senior Manager, Data Science",
    # Data science plus analytics, no engineering discipline named.
    "Data Science and Analytics Manager",
    # Product is the occupation; nothing is coordinated.
    "Technical Product Manager, Data Engineering Platform",
]


@pytest.mark.parametrize("title", JOINT_ROLE_TITLES)
def test_joint_discipline_title_is_in_lane(title):
    from app.services.local_agent_service import _title_is_in_lane

    assert _title_is_in_lane(title, SAVED_ROLES), title


@pytest.mark.parametrize("title", STILL_OUT_TITLES)
def test_conflict_only_discipline_stays_out(title):
    from app.services.local_agent_service import _title_is_in_lane

    assert not _title_is_in_lane(title, SAVED_ROLES), title


def test_single_role_still_admits_the_joint_title():
    from app.services.local_agent_service import _title_is_in_lane

    assert _title_is_in_lane(
        "Manager, Data Engineering and Applied Data Science", ["Manager, Data Engineering"]
    )


def test_data_center_is_never_excused_by_coordination():
    from app.services.local_agent_service import _title_is_in_lane

    assert not _title_is_in_lane(
        "Data Center Operations & Data Engineering Manager", ["Data Engineering Manager"]
    )
