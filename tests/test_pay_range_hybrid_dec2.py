"""Pay floor reads the whole range; a stated hybrid policy beats a remote flag.

Owner (Dec 2 2026), who left his last job at $190k base and keeps a $200k
floor: "its hard to lower my range". His board compared the MIDPOINT of a
pay range to the floor, so these real postings never showed although $200k
sits inside their range:

- Berkshire Hathaway Homestate, Data Platform Engineering Manager, $174k-$222k
- LegalZoom (LA), Staff Data Engineer, $140.5k-$249.7k
- Cribl, Staff Data Engineer, $170k-$220k

Ruling ("range"): a job passes the floor when the top of its stated range
reaches it, and the card says so ("$200k near top of range") so he knows to
negotiate. The ceiling keeps its midpoint rule.

Then: "your example of berkshire hathaway, it says its in the bay area ...
it says it's hybrid. I'm in LA, and dont mind hybrid or remote as long as i
dont have to move". Built In marks that posting jobLocationType TELECOMMUTE
(its card reads "Remote or Hybrid"), Questboard trusted that flag like an
ATS isRemote, and skipped the description, which says "Work From Home
Program (up to 2 days per week upon eligibility)" at Bay Area offices.
Treating Built In's flag as a plain hint was checked and rejected: it would
flip 24 of 152 stored Built In remote rows, many truly remote (#LI-Remote,
"remote-first", "remote office full-time"). Only an explicit hybrid POLICY
(capped work-from-home days, or a lone #LI-Hybrid tag) overrides the flag.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT / "backend"), str(ROOT / "src")):
    if _p in sys.path:
        sys.path.remove(_p)
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(1, str(ROOT / "src"))


# -- pay floor reads the range ----------------------------------------------------


def test_a_range_that_reaches_the_floor_passes_the_pull():
    from job_finder.pipeline import _job_salary_passes

    berkshire = {"salary_min": 174000.0, "salary_max": 222000.0}
    assert _job_salary_passes(berkshire, 200000.0)


def test_a_range_that_tops_out_under_the_floor_still_drops():
    from job_finder.pipeline import _job_salary_passes

    assert not _job_salary_passes({"salary_min": 150000.0, "salary_max": 190000.0}, 200000.0)


def test_single_stated_bounds_keep_their_meaning():
    from job_finder.pipeline import _job_salary_passes

    assert not _job_salary_passes({"salary_max": 190000.0}, 200000.0)
    assert _job_salary_passes({"salary_min": 210000.0}, 200000.0)
    assert _job_salary_passes({}, 200000.0)


def test_the_note_names_the_floor_only_when_it_sits_above_the_midpoint():
    from job_finder.pay_floor import pay_floor_note

    assert pay_floor_note(174000.0, 222000.0, 200000.0) == "$200k near top of range"
    assert pay_floor_note(212500.0, 255000.0, 200000.0) == ""
    assert pay_floor_note(None, None, 200000.0) == ""
    assert pay_floor_note(150000.0, 190000.0, 200000.0) == ""
    assert pay_floor_note(160000.0, 200000.0, 185000.0) == "$185k near top of range"
    assert pay_floor_note(174000.0, 222000.0, None) == ""


# -- board ------------------------------------------------------------------------


@pytest.fixture()
def board_db(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db_path = data_dir / "job_tracker.db"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("JOB_FINDER_DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("HOSTED_MODE", "false")
    monkeypatch.setenv("MANAGE_SCHEMA_ON_STARTUP", "true")

    from app.models.database import get_db, init_db
    from app.models.workspace import Workspace, WorkspacePreferences
    from job_finder.models import database as jf_db

    init_db(str(db_path))
    jf_db.init_db(str(db_path))
    generator = get_db()
    db = next(generator)
    now = datetime.now(timezone.utc)
    db.add(Workspace(id="local", name="Local", slug="local", last_active_at=now, expires_at=now + timedelta(days=7)))
    db.add(
        WorkspacePreferences(
            workspace_id="local",
            roles_json=json.dumps(["Data Engineering Manager", "Staff Data Engineer"]),
            keywords_json="[]",
            workplace_preference="remote_friendly",
            max_days_old=30,
            min_base=200000.0,
            preferred_places_json=json.dumps([{"label": "Los Angeles, CA"}]),
        )
    )
    db.commit()
    yield db, db_path
    db.close()
    try:
        next(generator)
    except StopIteration:
        pass


def _add(db, title: str, company: str, **fields):
    from job_finder.models.database import ApplicationRecord

    now = datetime.now(timezone.utc)
    row = ApplicationRecord(
        job_title=title,
        company=company,
        job_url=fields.pop("job_url", f"https://jobs.example/{company.replace(' ', '-').lower()}/{abs(hash(title))}"),
        location=fields.pop("location", "Los Angeles, CA"),
        state_codes=fields.pop("state_codes", ",CA,"),
        remote_scope=fields.pop("remote_scope", "us"),
        is_remote=fields.pop("is_remote", False),
        work_type=fields.pop("work_type", "onsite"),
        source=fields.pop("source", "greenhouse"),
        vertical="career",
        description=fields.pop("description", "Lead the data platform team."),
        date_posted=fields.pop("date_posted", now.isoformat()),
        date_confidence="exact",
        date_found=now,
        **fields,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _board(db):
    from app.api.applications import list_profile_work

    return list_profile_work(
        search=None,
        location=None,
        location_strict=False,
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        is_remote=None,
        founding_only=False,
        posted_within_days=None,
        found_within_days=None,
        timezone_name="UTC",
        source_category=None,
        level=None,
        sort_by="date_found",
        page=1,
        page_size=50,
        workspace=SimpleNamespace(workspace=SimpleNamespace(id="local")),
        db=db,
    )


def test_board_shows_a_range_that_reaches_the_saved_floor_with_a_note(board_db):
    db, _ = board_db
    _add(db, "Staff Data Engineer", "LegalZoom", salary_min=140500.0, salary_max=249700.0)
    _add(db, "Data Engineering Manager", "Webflow", salary_min=212500.0, salary_max=255000.0)
    _add(db, "Staff Data Engineer", "Lowball", salary_min=150000.0, salary_max=190000.0)
    _add(db, "Data Engineering Manager", "Quiet Pay")

    items = {item.company: item for item in _board(db).items}
    assert set(items) == {"LegalZoom", "Webflow", "Quiet Pay"}
    assert items["LegalZoom"].pay_note == "$200k near top of range"
    assert items["Webflow"].pay_note == ""
    assert items["Quiet Pay"].pay_note == ""


# -- hybrid policy beats a board's remote flag ---------------------------------------

BERKSHIRE_LOCATION = (
    "Canada; California, United States; Fremont, California, United States; "
    "Oakland, California, United States; San Francisco, California, United States"
)
BERKSHIRE_DESCRIPTION = (
    "Lead our data platform team. WHAT WE OFFER Work From Home Program "
    "(up to 2 days per week upon eligibility) Modern Office Setting "
    "Free On-Site Fitness Facility Free On-Site Garage Parking"
)


def test_capped_work_from_home_days_make_a_flagged_remote_job_hybrid():
    from job_finder.company_classifier import classify_work_type

    assert (
        classify_work_type(BERKSHIRE_LOCATION, BERKSHIRE_DESCRIPTION, True, remote_flag_reported=True)
        == "hybrid"
    )


def test_a_lone_linkedin_hybrid_tag_beats_the_flag_but_not_when_remote_is_tagged_too():
    from job_finder.company_classifier import classify_work_type

    location = "California, United States; Santa Clara, California, United States"
    assert classify_work_type(location, "Build data products. #LI-Hybrid", True, remote_flag_reported=True) == "hybrid"
    assert (
        classify_work_type(location, "Build data products. #LI-Hybrid / #LI-Remote", True, remote_flag_reported=True)
        == "remote"
    )


def test_office_chatter_still_does_not_override_a_reported_remote_flag():
    from job_finder.company_classifier import classify_work_type

    description = "Fully distributed team. Optional office in Austin if you live nearby."
    assert classify_work_type("Austin, Texas, United States", description, True, remote_flag_reported=True) == "remote"


def test_repair_relabels_a_stored_hybrid_policy_row_and_drops_it_from_an_la_board(board_db):
    db, db_path = board_db
    row = _add(
        db,
        "Data Engineering Manager",
        "Berkshire Hathaway Homestate Companies",
        location=BERKSHIRE_LOCATION,
        description=BERKSHIRE_DESCRIPTION,
        is_remote=True,
        work_type="remote",
        source="builtin",
    )
    truly_remote = _add(
        db,
        "Staff Data Engineer",
        "CrowdStrike",
        location="United States; Ontario, Canada",
        description="Own the data platform. #LI-Remote",
        is_remote=True,
        work_type="remote",
        source="builtin",
    )
    assert "Berkshire Hathaway Homestate Companies" in {i.company for i in _board(db).items}

    from job_finder.models.hybrid_policy_repair import repair_hybrid_policy

    engine = db.get_bind()
    # init_db already ran startup repairs on the empty table and recorded the
    # version; force replays it the way test_contract_roles does.
    assert repair_hybrid_policy(engine, force=True) == 1
    db.expire_all()
    db.refresh(row)
    db.refresh(truly_remote)
    assert (row.work_type, bool(row.is_remote)) == ("hybrid", False)
    assert (truly_remote.work_type, bool(truly_remote.is_remote)) == ("remote", True)
    assert {i.company for i in _board(db).items} == {"CrowdStrike"}
    # versioned: a second run is a no-op
    assert repair_hybrid_policy(engine) == 0
