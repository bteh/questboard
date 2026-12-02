"""Pay stated at the bottom of a long posting reaches the card.

Owner (Dec 2 2026) found SpaceX "Sr. Software Engineer (AI Data
Engineering)" on Blind at $165,000 - $265,000; his Questboard card for the
same Greenhouse posting showed no pay. Cause: `_strip_html` cuts every
description to 3,000 characters, and `finalize_scraper_jobs` parses pay from
that excerpt, so a storage cap decided which jobs have pay. 131 of the 146
Greenhouse cards on his board showed no pay; in a live sample, 13 of 32 state
pay in the full text (Omada $179.4k-$224.3k, Lithic $169k-$265k). 28 scrapers
share `_strip_html`, so the fix belongs at that shared step, not per scraper.

A re-scrape of the same link also never filled pay on a stored row, so the
existing SpaceX card would have stayed blank after the scraper fix.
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

SPACEX_PAY_LINE = (
    "<p><strong>COMPENSATION AND BENEFITS:</strong></p>"
    "<p>Pay range: Sr. Software Engineer/Level II: $165,000.00 - $265,000.00/per year</p>"
)


def _long_posting_html() -> str:
    body = "".join(
        f"<p>Build AI-powered tools that review flight and test data, paragraph {n}. "
        "You will own pipelines, data models, and the agents that use them.</p>"
        for n in range(60)
    )
    return f"<div class='content-intro'>{body}</div>{SPACEX_PAY_LINE}"


def test_pay_at_the_bottom_survives_the_shared_html_step():
    from job_finder.tools.scrapers._utils import _strip_html, finalize_scraper_jobs

    html = _long_posting_html()
    assert len(html) > 6000
    job = {"title": "Sr. Software Engineer (AI Data Engineering)", "description": _strip_html(html), "vertical": "career"}
    finalize_scraper_jobs([job])

    assert (job.get("salary_min"), job.get("salary_max")) == (165000.0, 265000.0)
    assert job.get("salary_source") == "parsed_from_description"
    # storage stays capped
    assert len(job["description"]) <= 3000


def test_a_quest_row_still_never_reads_pay_from_prose():
    from job_finder.tools.scrapers._utils import _strip_html, finalize_scraper_jobs

    job = {"title": "Focus group", "description": _strip_html(_long_posting_html()), "vertical": "think"}
    finalize_scraper_jobs([job])
    assert job.get("salary_min") is None and job.get("salary_max") is None
    assert len(job["description"]) <= 3000


def test_greenhouse_card_carries_the_spacex_pay(monkeypatch):
    from job_finder.tools.scrapers import greenhouse
    from job_finder.tools.scrapers._utils import finalize_scraper_jobs

    payload = {
        "jobs": [
            {
                "title": "Sr. Software Engineer (AI Data Engineering)",
                "location": {"name": "Hawthorne, CA"},
                "absolute_url": "https://boards.greenhouse.io/spacex/jobs/8880858002?gh_jid=8880858002",
                "content": _long_posting_html().replace("<", "&lt;").replace(">", "&gt;"),
                "first_published": "2026-10-08T20:39:29-04:00",
                "updated_at": "2026-11-25T17:55:59-05:00",
            }
        ]
    }
    monkeypatch.setattr(greenhouse, "_get_json", lambda *a, **k: payload)
    jobs = greenhouse._fetch_company_jobs("spacex", ["Senior Data Engineer", "AI Data Engineering"])
    assert jobs, "the SpaceX title should match the saved roles"
    finalize_scraper_jobs(jobs)
    assert (jobs[0].get("salary_min"), jobs[0].get("salary_max")) == (165000.0, 265000.0)


@pytest.fixture()
def jf_db(tmp_path, monkeypatch):
    db_path = tmp_path / "job_tracker.db"
    monkeypatch.setenv("JOB_FINDER_DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    from job_finder.models import database

    database.init_db(str(db_path))
    yield database
    if database._SessionLocal is not None:
        database._SessionLocal.remove()


def test_a_rescrape_of_the_same_link_fills_pay_a_stored_row_lacks(jf_db):
    url = "https://boards.greenhouse.io/spacex/jobs/8880858002?gh_jid=8880858002"
    jf_db.save_application(job_title="Sr. Software Engineer (AI Data Engineering)", company="SpaceX", job_url=url)
    jf_db.save_application(
        job_title="Sr. Software Engineer (AI Data Engineering)",
        company="SpaceX",
        job_url=url,
        salary_min=165000.0,
        salary_max=265000.0,
        salary_period="yearly",
        salary_min_annualized=165000.0,
        salary_max_annualized=265000.0,
        salary_source="parsed_from_description",
    )
    session = jf_db.get_session()
    row = session.query(jf_db.ApplicationRecord).filter_by(job_url=url).one()
    assert (row.salary_min, row.salary_max) == (165000.0, 265000.0)
    assert (row.salary_min_annualized, row.salary_max_annualized) == (165000.0, 265000.0)
    assert row.salary_source == "parsed_from_description"
    session.close()


def test_a_rescrape_never_overwrites_pay_a_stored_row_already_has(jf_db):
    url = "https://jobs.lever.co/acme/1"
    jf_db.save_application(
        job_title="Staff Data Engineer", company="Acme", job_url=url,
        salary_min=200000.0, salary_max=240000.0, salary_source="reported",
    )
    jf_db.save_application(
        job_title="Staff Data Engineer", company="Acme", job_url=url,
        salary_min=90000.0, salary_max=95000.0, salary_source="parsed_from_description",
    )
    session = jf_db.get_session()
    row = session.query(jf_db.ApplicationRecord).filter_by(job_url=url).one()
    assert (row.salary_min, row.salary_max, row.salary_source) == (200000.0, 240000.0, "reported")
    session.close()


def test_the_live_spacex_shape_with_boilerplate_after_the_band():
    """The live posting (8880858002) runs 7,234 characters with the band at
    5,193 and ~2,000 characters of benefits and ITAR copy after it. The old
    salary scan read the first 4,000 and the last 2,000, so even the full text
    parsed to nothing."""
    from job_finder.tools.scrapers._utils import _strip_html, finalize_scraper_jobs

    duties = "".join(
        f"<p>Design data pipelines and AI agents for test data review, item {n}.</p>"
        for n in range(80)
    )
    band = (
        "<p>COMPENSATION AND BENEFITS:</p><p>Pay Range: Level 3: $165,000.00 - "
        "$265,000.00 Your actual level and base salary will be determined on a "
        "case-by-case basis.</p>"
    )
    after = "".join(
        f"<p>ITAR REQUIREMENTS and equal opportunity statement, clause {n}.</p>"
        for n in range(32)
    )
    text = _strip_html(duties + band + after)
    pay_at = text.find("$165,000.00")
    assert pay_at > 4000 and len(text) - pay_at > 2000, "the band must sit in the old gap"

    job = {"title": "Sr. Software Engineer (AI Data Engineering)", "description": text, "vertical": "career"}
    finalize_scraper_jobs([job])
    assert (job.get("salary_min"), job.get("salary_max")) == (165000.0, 265000.0)


def test_the_full_text_never_leaves_the_shared_step():
    from job_finder.tools.scrapers._utils import _strip_html, finalize_scraper_jobs

    long_text = _strip_html(_long_posting_html())
    parsed = {"title": "Sr. Software Engineer", "description": long_text, "vertical": "career"}
    reported = {
        "title": "Data Engineer", "description": long_text, "description_full": long_text,
        "salary_min": 150000.0, "salary_max": 180000.0, "salary_period": "yearly",
    }
    finalize_scraper_jobs([parsed, reported])
    for job in (parsed, reported):
        assert "description_full" not in job
        assert len(job["description"]) <= 3000
    assert (reported["salary_min"], reported["salary_source"]) == (150000.0, "reported")


def test_a_registry_run_parses_the_full_text_and_discovery_sees_the_excerpt(monkeypatch):
    import importlib

    registry_module = importlib.import_module("job_finder.tools.scrapers._registry")
    from job_finder import company_taxonomy
    from job_finder.models import database as database_module
    from job_finder.tools.scrapers._utils import _strip_html

    seen_lengths: list[int] = []

    def _observe(jobs, **_kwargs):
        seen_lengths.extend(len(job["description"]) for job in jobs)
        return 0

    def _source(**_kwargs):
        return [{
            "title": "Sr. Software Engineer (AI Data Engineering)",
            "company": "SpaceX",
            "location": "Hawthorne, CA",
            "url": "https://boards.greenhouse.io/spacex/jobs/8880858002",
            "source": "fake_ats",
            "description": _strip_html(_long_posting_html()),
        }]

    meta = registry_module.ScraperMeta(
        name="fake_ats", display_name="Fake ATS", url="https://fake.example",
        description="", category="ats", enabled_by_default=True, search_fn=_source,
    )
    monkeypatch.setitem(registry_module._REGISTRY, "fake_ats", meta)
    monkeypatch.setattr(company_taxonomy, "observe_jobs", _observe)
    monkeypatch.setattr(database_module, "record_scrape_runs", lambda runs: None)

    jobs = registry_module.run_scrapers(names=["fake_ats"])

    assert seen_lengths and max(seen_lengths) <= 3000
    assert len(jobs) == 1
    assert (jobs[0]["salary_min"], jobs[0]["salary_max"]) == (165000.0, 265000.0)
    assert "description_full" not in jobs[0]
    assert len(jobs[0]["description"]) <= 3000


def test_a_cross_source_merge_takes_pay_as_one_set(jf_db):
    description = "Own the data platform, production pipelines, and the agents that use them."
    jf_db.save_application(
        job_title="Senior Data Engineer", company="YipitData", location="US Remote",
        job_url="https://builtin.com/job/senior-data-engineer/1", source="builtin",
        description=description, is_remote=True,
    )
    merged = jf_db.save_application(
        job_title="Senior Data Engineer", company="YipitData", location="US Remote",
        job_url="https://job-boards.greenhouse.io/yipitdata/jobs/2", source="greenhouse",
        description=description, is_remote=True,
        salary_min=160000.0, salary_max=200000.0, salary_period="yearly", salary_currency="USD",
        salary_min_annualized=160000.0, salary_max_annualized=200000.0,
        salary_source="reported",
    )
    assert jf_db.get_session().query(jf_db.ApplicationRecord).count() == 1
    assert (merged.salary_min, merged.salary_max, merged.salary_period) == (160000.0, 200000.0, "yearly")
    assert (merged.salary_min_annualized, merged.salary_source) == (160000.0, "reported")


def test_a_cross_source_merge_never_pairs_one_bound_with_another_listings_pay(jf_db):
    description = "Lead the analytics engineering team and its warehouse."
    jf_db.save_application(
        job_title="Analytics Engineering Manager", company="Acme", location="US Remote",
        job_url="https://builtin.com/job/analytics-engineering-manager/3", source="builtin",
        description=description, is_remote=True, salary_max=215000.0,
    )
    merged = jf_db.save_application(
        job_title="Analytics Engineering Manager", company="Acme", location="US Remote",
        job_url="https://job-boards.greenhouse.io/acme/jobs/4", source="greenhouse",
        description=description, is_remote=True,
        salary_min=60.0, salary_max=80.0, salary_period="hourly",
        salary_min_annualized=124800.0, salary_max_annualized=166400.0,
        salary_source="parsed_from_description",
    )
    assert (merged.salary_min, merged.salary_max) == (None, 215000.0)
    assert merged.salary_period == ""
    assert merged.salary_min_annualized is None


def test_the_description_repair_keeps_the_stored_cap():
    from job_finder.models.maintenance import _reclean

    dirty = "&lt;p&gt;" + ("Own the pipelines. " * 400) + "&lt;/p&gt;"
    assert len(_reclean(dirty)) <= 3000
