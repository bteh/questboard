"""Startups & founding shelf audit, Nov 30 2026.

Owner question: "are startups & founding truly all returning accurately?
Are we missing anything?" A read-only audit of his board found:

- late-stage giants on the startup shelf (Stripe, Anthropic, Discord,
  Anduril, Cohere ride the "Elite Startup" tier); owner ruling: drop giants
- a founding seat inside a large firm counted as a startup (Baker Tilly:
  "join the founding team of the firm's AI product group")
- region leaks: TRM Labs "South America" and "... (Canada)" rows passed as
  US-remote
- real startups never tagged (Horizon3.ai, SentiLink, Lightspark): nothing
  carries a funding stage for companies outside the YC snapshot, although
  Getro reports one per organization
- VC portfolio boards never searched: Getro collections for Thrive 2105,
  General Catalyst 222, Khosla 257, Insight 246, Upfront 184, Bonfire 790
  (verified live: 22-24 data-engineering titles in the first 40 results for
  Thrive, General Catalyst, and Khosla; none of their jobs appear in the
  Community collection 8870 that Questboard searches today)
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKEND_PATH = str(ROOT / "backend")
SRC_PATH = str(ROOT / "src")
for _path in (BACKEND_PATH, SRC_PATH):
    if _path in sys.path:
        sys.path.remove(_path)
sys.path.insert(0, BACKEND_PATH)
sys.path.insert(1, SRC_PATH)


# -- missing VC portfolio boards ------------------------------------------------

FUND_COLLECTIONS = {2105, 222, 257, 246, 184, 790}


def _getro_job(n: int, org: str = "Acme", stage: str | None = "series_a") -> dict:
    return {
        "id": n,
        "title": "Senior Data Engineer",
        "url": f"https://jobs.example.com/{n}",
        "organization": {"name": org, "stage": stage, "head_count": 3},
        "locations": ["Los Angeles, CA, USA"],
        "work_mode": "hybrid",
    }


def test_fund_boards_are_searched_and_capped(monkeypatch):
    from job_finder.tools.scrapers import getro_startups

    calls: list[tuple[int, int]] = []

    def fake_fetch(collection_id, page, query=""):
        calls.append((collection_id, page))
        # Every collection always has a full page, so only the caps stop it.
        return [_getro_job(collection_id * 1000 + page * 100 + i) for i in range(getro_startups._PAGE_SIZE)]

    monkeypatch.setattr(getro_startups, "_fetch_search", fake_fetch)
    getro_startups.search_getro_startups(roles=["Data Engineer"], max_results=300)
    searched = {cid for cid, _ in calls}
    assert FUND_COLLECTIONS <= searched, FUND_COLLECTIONS - searched
    # The two original collections keep their depth; each fund board stops at
    # two pages per query so six new boards cost ~70 requests, not ~150.
    fund_pages = {page for cid, page in calls if cid in FUND_COLLECTIONS}
    assert max(fund_pages) <= 1
    assert any(page >= 2 for cid, page in calls if cid in (8870, 89))


def test_eight_boards_are_not_cut_at_three_hundred(monkeypatch):
    """Live, Nov 30 2026: the owner's 14 roles drew 578 matching rows from the
    eight collections in 21 seconds, and the old 300 clamp dropped the later
    role families ("data platform", "analytics engineer") entirely."""
    from job_finder.tools.scrapers import getro_startups
    from job_finder.tools.scrapers._registry import get_registry

    def fake_fetch(collection_id, page, query=""):
        return [_getro_job(hash((collection_id, page, query, i)) % 10**9) for i in range(getro_startups._PAGE_SIZE)]

    monkeypatch.setattr(getro_startups, "_fetch_search", fake_fetch)
    rows = getro_startups.search_getro_startups(roles=["Data Engineer"], max_results=600)
    assert len(rows) == 600
    assert (get_registry()["getro_startups"].result_ceiling or 0) >= 600


# -- Getro's organization stage becomes a funding stage --------------------------


@pytest.mark.parametrize(
    "stage, expected",
    [
        ("series_a", "series a"),
        ("seed", "seed"),
        ("series_c_plus", "series c"),
        ("series_d", "series d"),
    ],
)
def test_getro_stage_is_carried_as_funding(stage, expected):
    from job_finder.tools.scrapers.getro import _normalize_job

    row = _normalize_job(_getro_job(1, stage=stage))
    assert expected in str(row.get("funding_stage") or "").lower()


@pytest.mark.parametrize("stage", ["other", "undisclosed", None, ""])
def test_getro_unknown_stage_states_nothing(stage):
    from job_finder.tools.scrapers.getro import _normalize_job

    assert not _normalize_job(_getro_job(1, stage=stage)).get("funding_stage")


def test_company_funding_learned_on_a_vc_board_reaches_its_other_listings(tmp_path, monkeypatch):
    """Circadia Health is Series A on Khosla's Getro board; its own Ashby
    posting says nothing about funding, so it never reached the shelf."""
    from job_finder import company_taxonomy
    from job_finder.company_signals import fill_funding_from_text

    monkeypatch.setattr(company_taxonomy, "_CACHE_PATH", tmp_path / "company_catalog.json")
    monkeypatch.setattr(company_taxonomy, "_CATALOG_CACHE_PATH", "")

    company_taxonomy.observe_jobs(
        [{"title": "Data Engineer", "company": "Circadia Health", "source": "getro_startups",
          "url": "https://jobs.example.com/1", "funding_stage": "Series A"}],
        source_category="vc",
    )
    ashby_row = {"title": "Senior Data Engineer", "company": "Circadia Health",
                 "url": "https://jobs.ashbyhq.com/circadia/abc", "description": "We build health tech."}
    fill_funding_from_text(ashby_row)
    assert "series a" in str(ashby_row.get("funding_stage") or "").lower()

    # A stage the row's own source states always wins over the catalog.
    stated = {"title": "Data Engineer", "company": "Circadia Health", "funding_stage": "Series B",
              "url": "https://x.example/2"}
    fill_funding_from_text(stated)
    assert stated["funding_stage"] == "Series B"


def test_catalog_never_lends_a_stage_to_a_known_giant(tmp_path, monkeypatch):
    """Anduril appears on Thrive and General Catalyst boards; it is on the
    curated list and must not become a Series-something startup."""
    from job_finder import company_taxonomy
    from job_finder.company_signals import fill_funding_from_text

    monkeypatch.setattr(company_taxonomy, "_CACHE_PATH", tmp_path / "company_catalog.json")
    monkeypatch.setattr(company_taxonomy, "_CATALOG_CACHE_PATH", "")
    company_taxonomy.observe_jobs(
        [{"title": "Data Engineer", "company": "Anduril", "source": "getro_startups",
          "url": "https://jobs.example.com/9", "funding_stage": "Series F"}],
        source_category="vc",
    )
    row = {"title": "Data Engineer", "company": "Anduril", "url": "https://boards.greenhouse.io/anduril/1"}
    fill_funding_from_text(row)
    assert not row.get("funding_stage")


# -- region leaks ---------------------------------------------------------------


def test_south_america_is_not_us_remote():
    from job_finder.remote_scope import classify_remote_scope

    assert classify_remote_scope("South America") == "intl"
    assert classify_remote_scope("Remote - Central America") == "intl"


def test_a_country_in_the_title_scopes_a_broad_region():
    """TRM Labs: "Senior or Staff Software Engineer, Data Platform (Canada)"
    listed at "North America"."""
    from job_finder.remote_scope import classify_remote_scope

    title = "Senior or Staff Software Engineer, Data Platform (Canada)"
    assert classify_remote_scope("North America", title=title) == "intl"
    # A US marker in the title keeps it US.
    assert classify_remote_scope("North America", title="Tech Lead, Data Product (US)") == "us"
    # A specific US place is not overridden by a title aside.
    assert classify_remote_scope("Austin, TX", title="Data Engineer (Canada team)") == "us"


def test_stored_title_scoped_rows_are_rescoped_once():
    from job_finder.models.remote_scope_title_repair import REMOTE_SCOPE_TITLE_REPAIR_VERSION

    # v1 ran before country-in-title qualifiers existed; stored rows need v2.
    assert REMOTE_SCOPE_TITLE_REPAIR_VERSION >= 2


# -- the shelf itself ----------------------------------------------------------


@pytest.fixture()
def shelf_db(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db_path = data_dir / "job_tracker.db"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("JOB_FINDER_DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("HOSTED_MODE", "false")
    monkeypatch.setenv("MANAGE_SCHEMA_ON_STARTUP", "true")

    from app.models.database import get_db, init_db
    from job_finder.models import database as job_db

    init_db(str(db_path))
    job_db.init_db(str(db_path))
    generator = get_db()
    db = next(generator)
    yield db
    db.close()
    try:
        next(generator)
    except StopIteration:
        pass


def _row(db, company, title, *, company_type="Unknown", funding_stage="", description="",
         source="ashby"):
    from job_finder.models.database import ApplicationRecord

    now = datetime.now(timezone.utc)
    rec = ApplicationRecord(
        job_title=title, company=company, job_url=f"https://jobs.example.com/{company}/{title}",
        source=source, vertical="career", location="Remote", is_remote=True, remote_scope="us",
        company_type=company_type, funding_stage=funding_stage, description=description,
        date_posted=now.isoformat(), date_confidence="exact", date_found=now,
        last_seen_at=now - timedelta(hours=1),
    )
    db.add(rec)
    db.commit()
    return rec


def _shelf(db) -> set[str]:
    from app.services import application_service

    rows, _ = application_service.get_applications(db, source_category="startup", page_size=200)
    return {r.company for r in rows}


def test_giants_leave_the_startup_shelf(shelf_db):
    # Curated unicorns carry no funding stage (known-list companies skip it).
    _row(shelf_db, "Stripe", "Engineering Manager, Data", company_type="Elite Startup")
    _row(shelf_db, "Anthropic", "Staff Data Engineer", company_type="Elite Startup")
    # Series D or later is late stage, whatever the tier.
    _row(shelf_db, "Late Co", "Director, Data", company_type="Elite Startup", funding_stage="series d")
    _row(shelf_db, "Later Co", "Data Engineer", company_type="Growth Stage", funding_stage="Series E")
    # Well-funded but still Series B/C stays: that is a startup.
    _row(shelf_db, "Function Health", "Staff Data Engineer", company_type="Elite Startup", funding_stage="series b")
    _row(shelf_db, "Atticus", "Lead Data Engineer", company_type="Elite Startup", funding_stage="series c")
    _row(shelf_db, "Mainstay", "Senior Data Engineer", company_type="Early Startup", funding_stage="series a")
    _row(shelf_db, "Curri", "Director, Data & AI", company_type="Growth Stage", funding_stage="YC S19 (growth)")
    shelf = _shelf(shelf_db)
    assert shelf == {"Function Health", "Atticus", "Mainstay", "Curri"}, shelf


def test_founding_inside_a_large_firm_is_not_a_startup(shelf_db):
    _row(shelf_db, "Baker Tilly US", "Sr Data Engineer", source="linkedin",
         description="Baker Tilly is seeking a Sr Data Engineer to join the founding team "
                     "of the firm's AI product group (APG).")
    # A startup's first data hire stays (Recare Deutschland GmbH).
    _row(shelf_db, "Recare", "Senior Data Engineer", source="arbeitnow",
         description="You will be the first data engineer in a new data team.")
    shelf = _shelf(shelf_db)
    assert "Baker Tilly US" not in shelf
    assert "Recare" in shelf


def test_a_founding_seat_at_a_giant_is_not_a_startup(shelf_db):
    _row(shelf_db, "Stripe", "Data Engineer", company_type="Elite Startup",
         description="Be the first data engineer on our new payments-data team.")
    _row(shelf_db, "Amazon", "Data Engineer", company_type="FAANG+",
         description="Join the founding team of a new Amazon business.")
    assert _shelf(shelf_db) == set()
