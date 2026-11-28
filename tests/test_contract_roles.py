"""Contract roles in Find Work: sourced, stored, filtered, and kept past the
staffing setting.

Owner request, 2026-11-28: find contract roles for two resumes (a data
engineer and an IT support analyst near Covina). Before this, the board's
job type was dropped at save time and the staffing setting hid most
contract work, since agencies are the employer of record for W2 contracts.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKEND_PATH = str(ROOT / "backend")
SRC_PATH = str(ROOT / "src")
for _path in (BACKEND_PATH, SRC_PATH):
    if _path in sys.path:
        sys.path.remove(_path)
sys.path.insert(0, BACKEND_PATH)
sys.path.insert(1, SRC_PATH)

from job_finder.tools.scrapers import indeed_contract  # noqa: E402

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)


def _indeed_row(title, company, url, job_type="contract", days_ago=2, **kw):
    return {
        "title": title,
        "company": company,
        "location": kw.pop("location", "Remote, USA"),
        "url": url,
        "source": "indeed",
        "description": kw.pop("description", ""),
        "job_type": job_type,
        "date_posted": (NOW - timedelta(days=days_ago)).date().isoformat(),
        **kw,
    }


# -- the source -------------------------------------------------------------


def test_filter_keeps_stated_contracts_and_stamps_the_type():
    rows = [
        _indeed_row("Data Engineer", "Delan Associates, Inc", "https://www.indeed.com/viewjob?jk=1"),
        _indeed_row("Help Desk Analyst (Contract)", "Din Tai Fung",
                    "https://www.indeed.com/viewjob?jk=2", job_type="fulltime"),
        # Indeed sometimes ignores its own filter: a plain full-time row drops
        _indeed_row("Data Engineer", "Full Time Co", "https://www.indeed.com/viewjob?jk=3",
                    job_type="fulltime"),
        _indeed_row("Data Engineer", "Old Co", "https://www.indeed.com/viewjob?jk=4", days_ago=40),
        # the same posting from a second search term
        _indeed_row("Data Engineer", "Delan Associates, Inc", "https://www.indeed.com/viewjob?jk=1"),
    ]
    kept = indeed_contract.filter_rows(rows, max_results=50, max_days_old=14, now=NOW)
    assert [(r["company"], r["employment_type"]) for r in kept] == [
        ("Delan Associates, Inc", "contract"),
        ("Din Tai Fung", "contract"),
    ]
    assert {r["source"] for r in kept} == {"indeed-contract"}


def test_tasks_cover_each_saved_role_at_each_place_and_remote():
    tasks = indeed_contract.search_tasks(
        ["Data Engineer", "Analytics Engineer", "data engineer "], ["Los Angeles, CA", "Remote"]
    )
    assert ("Data Engineer", "Los Angeles, CA", None, False) in tasks
    assert ("Data Engineer", "USA", None, True) in tasks
    assert len(tasks) == 4  # two roles (exact repeat dropped) x two places


def test_tasks_cap_roles_so_expansion_cannot_blow_the_time_budget():
    roles = [f"Role {i}" for i in range(20)]
    tasks = indeed_contract.search_tasks(roles, ["Remote"])
    assert len(tasks) == indeed_contract.MAX_ROLES


def test_tasks_search_individual_contributor_titles_first():
    """The owner's saved roles: eight leadership titles, then two IC ones."""
    saved = [
        "Data Engineering Manager", "Senior Data Engineering Manager", "Manager, Data Platform",
        "Director of Data Engineering", "Analytics Engineering Manager", "Manager, Data Products",
        "Engineering Manager, Data Infrastructure", "Manager, AI Data Enablement",
        "Lead Data Engineer", "Staff Data Engineer",
    ]
    terms = [task[0] for task in indeed_contract.search_tasks(saved, ["Remote"])]
    assert terms[:2] == ["Staff Data Engineer", "Lead Data Engineer"]
    assert "Director of Data Engineering" not in terms
    assert len(terms) == indeed_contract.MAX_ROLES


def test_search_asks_indeed_for_contracts_without_a_date_window(monkeypatch):
    calls = []

    def fake_search_jobs(**kw):
        calls.append(kw)
        return [_indeed_row("Data Engineer", f"Co {len(calls)}",
                            f"https://www.indeed.com/viewjob?jk={len(calls)}", days_ago=0)]

    monkeypatch.setattr("job_finder.tools.job_search_tool.search_jobs", fake_search_jobs)
    rows = indeed_contract.search_indeed_contract(
        roles=["Data Engineer"], locations=["Covina, CA", "Remote"], max_days_old=14
    )
    assert len(rows) == 2
    assert all(call["job_type"] == "contract" for call in calls)
    # Indeed drops job_type whenever hours_old is set
    assert all(call["hours_old"] is None for call in calls)
    assert all(call["boards"] == ["indeed"] for call in calls)
    remote = next(call for call in calls if call["location"] == "USA")
    assert remote["is_remote"] is True and remote["distance"] is None
    local = next(call for call in calls if call["location"] == "Covina, CA")
    assert local["is_remote"] is None and local["distance"] == indeed_contract.DISTANCE_MILES


def test_no_saved_roles_means_no_fetch(monkeypatch):
    def boom(**kw):
        raise AssertionError("must not search")

    monkeypatch.setattr("job_finder.tools.job_search_tool.search_jobs", boom)
    assert indeed_contract.search_indeed_contract(roles=[], locations=["Remote"]) == []


def test_source_runs_in_career_refreshes_by_default_and_can_be_turned_off():
    from job_finder.pipeline import _career_scraper_enabled
    from job_finder.tools.scrapers import get_registry

    meta = get_registry()["indeed-contract"]
    assert meta.vertical == "career" and meta.category == "jobspy"
    assert _career_scraper_enabled(meta, None) is True
    assert _career_scraper_enabled(meta, {"name": "indeed-contract", "enabled": False}) is False


# -- the staffing rule --------------------------------------------------------


def test_staffing_setting_hides_agency_reposts_but_not_agency_contracts():
    from job_finder.staffing import excluded_as_staffing

    assert excluded_as_staffing("Insight Global", "") is True
    assert excluded_as_staffing("Insight Global", "contract") is False
    assert excluded_as_staffing("TEKsystems", "contract_to_hire") is False
    assert excluded_as_staffing("Din Tai Fung", "") is False


def test_pull_keeps_agency_contract_rows_when_agencies_are_excluded():
    from job_finder.pipeline import JobFinderPipeline

    pipeline = JobFinderPipeline.__new__(JobFinderPipeline)
    pipeline.config = {"search_settings": {"exclude_staffing_agencies": True}}
    jobs = [
        {"title": "Data Engineer (Contract)", "company": "Insight Global"},
        {"title": "Data Engineer", "company": "Robert Half", "job_type": "contract"},
        {"title": "Data Engineer", "company": "Robert Half", "job_type": "fulltime"},
        {"title": "Data Engineer", "company": "Acme"},
    ]
    kept = pipeline.filter_staffing_agencies(jobs)
    assert [(j["company"], j.get("job_type")) for j in kept] == [
        ("Insight Global", None),
        ("Robert Half", "contract"),
        ("Acme", None),
    ]


# -- storage, board filter, and the agent's search_work --------------------------


@pytest.fixture()
def contract_db(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db_path = data_dir / "job_tracker.db"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("JOB_FINDER_DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("HOSTED_MODE", "false")
    monkeypatch.setenv("MANAGE_SCHEMA_ON_STARTUP", "true")

    from app.models.database import get_db, init_db
    from app.models.workspace import Workspace, WorkspacePreferences, WorkspaceResume
    from job_finder.models import database as job_db

    init_db(str(db_path))
    # save_application writes through job_finder's own engine; point it at
    # this test's file, not whichever DB an earlier test opened
    job_db.init_db(str(db_path))
    generator = get_db()
    db = next(generator)
    now = datetime.now(timezone.utc)
    db.add(Workspace(id="ws", name="WS", slug="ws", last_active_at=now,
                     expires_at=now + timedelta(days=7)))
    db.add(WorkspacePreferences(
        workspace_id="ws",
        roles_json=json.dumps(["Data Engineer"]),
        keywords_json=json.dumps([]),
        workplace_preference="remote_friendly",
        max_days_old=14,
        current_level="senior",
        exclude_staffing_agencies=True,
    ))
    db.add(WorkspaceResume(workspace_id="ws", original_filename="resume.pdf",
                           parse_status="parsed", file_sha256="b" * 64,
                           extracted_text="Data engineer.", updated_at=now))
    db.commit()
    yield db
    db.close()
    try:
        next(generator)
    except StopIteration:
        pass


def _save(title, company, url, **kw):
    from job_finder.models.database import save_application

    return save_application(
        job_title=title,
        company=company,
        job_url=url,
        location="Remote, USA",
        is_remote=True,
        source=kw.pop("source", "indeed"),
        workspace_id="ws",
        date_posted=datetime.now(timezone.utc).isoformat(),
        date_confidence="exact",
        **kw,
    )


def test_save_stores_the_board_label_and_never_erases_it(contract_db):
    rec = _save("Data Engineer", "Delan Associates", "https://www.indeed.com/viewjob?jk=a",
                job_type="contract")
    assert rec.employment_type == "contract"
    # a later pull from a source that states nothing keeps the type
    again = _save("Data Engineer", "Delan Associates", "https://www.indeed.com/viewjob?jk=a")
    assert again.employment_type == "contract"
    # a stated conversion path upgrades it
    upgraded = _save("Data Engineer", "Delan Associates", "https://www.indeed.com/viewjob?jk=a",
                     description="Contract-to-hire after six months.")
    assert upgraded.employment_type == "contract_to_hire"
    plain = _save("Data Engineer", "Acme", "https://acme.example/jobs/1", job_type="fulltime",
                  source="Greenhouse")
    assert plain.employment_type == ""


def test_quest_rows_never_carry_a_contract_type(contract_db):
    from job_finder.models.database import save_application

    rec = save_application(
        job_title="Event Staff (Temporary)", company="Venue", job_url="https://x.example/q",
        vertical="parttime", workspace_id="ws", job_type="temporary",
    )
    assert rec.employment_type == ""


def _seed_board(db):
    _save("Data Engineer", "Delan Associates", "https://www.indeed.com/viewjob?jk=1",
          job_type="contract", source="indeed-contract")
    _save("Data Engineer", "Insight Global", "https://www.indeed.com/viewjob?jk=2",
          job_type="contract", source="indeed-contract")
    _save("Data Engineer", "Robert Half", "https://www.indeed.com/viewjob?jk=3",
          job_type="fulltime")
    _save("Data Engineer", "Acme", "https://acme.example/jobs/2", source="Greenhouse")


def test_board_contract_filter_and_staffing_rule(contract_db):
    from app.services import application_service

    _seed_board(contract_db)
    rows, total = application_service.get_applications(
        contract_db, workspace_id="ws", contract_only=True, exclude_staffing_agencies=True,
    )
    assert total == 2
    assert {r.company for r in rows} == {"Delan Associates", "Insight Global"}
    rows, total = application_service.get_applications(
        contract_db, workspace_id="ws", exclude_staffing_agencies=True,
    )
    # the agency's full-time repost hides; its contract role stays
    assert {r.company for r in rows} == {"Delan Associates", "Insight Global", "Acme"}


def test_profile_work_contract_chip(contract_db):
    from app.api.applications import list_profile_work

    _seed_board(contract_db)
    response = list_profile_work(
        search=None, location=None, location_strict=False, salary_min=None,
        salary_max=None, is_remote=None, posted_within_days=None, source_category=None,
        page=1, page_size=24, contract_only=True,
        workspace=SimpleNamespace(workspace=SimpleNamespace(id="ws")), db=contract_db,
    )
    assert {item.company for item in response.items} == {"Delan Associates", "Insight Global"}
    assert {item.employment_type for item in response.items} == {"contract"}


def test_search_work_contract_only_for_the_agent(contract_db):
    from app.services import local_agent_service

    _seed_board(contract_db)
    result = local_agent_service.search_work(
        contract_db, workspace_id="ws", contract_only=True, page_size=20,
    )
    items = result.get("items") or result.get("candidates") or result.get("results")
    assert items is not None, sorted(result)
    assert {item["organization"] for item in items} == {"Delan Associates", "Insight Global"}
    assert {item["employment_type"] for item in items} == {"contract"}
    everything = local_agent_service.search_work(contract_db, workspace_id="ws", page_size=20)
    all_items = everything.get("items") or everything.get("candidates") or everything.get("results")
    by_org = {item["organization"]: item.get("employment_type") for item in all_items}
    assert "Acme" in by_org and by_org["Acme"] is None
    assert "Robert Half" not in by_org


def test_repair_backfills_old_rows_once(contract_db):
    from sqlalchemy import text

    from job_finder.models.employment_type_repair import repair_employment_types

    _save("Help Desk Analyst (Contract)", "Din Tai Fung", "https://www.indeed.com/viewjob?jk=9")
    engine = contract_db.get_bind()
    with engine.begin() as conn:
        conn.execute(text("UPDATE applications SET employment_type = ''"))
    assert repair_employment_types(engine, force=True) == 1
    with engine.begin() as conn:
        stored = conn.execute(text("SELECT employment_type FROM applications")).scalar()
    assert stored == "contract"
    assert repair_employment_types(engine) == 0  # recorded: never rescans
