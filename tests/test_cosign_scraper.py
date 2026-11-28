from unittest.mock import MagicMock

import pytest
from ddgs.exceptions import DDGSException

from job_finder.pipeline import _career_scraper_enabled
from job_finder.tools.scrapers import cosign, get_registry
from job_finder.tools.scrapers._utils import finalize_scraper_jobs


def hit(title="Data Engineer at Acme | Cosign", path="jobs/0ofgjzo0je"):
    return {"title": title, "href": f"https://cosign.co/{path}", "body": "Build data pipelines."}


@pytest.mark.parametrize("result", [
    hit(path="jobs"),
    {**hit(), "href": "https://cosign.co.example/jobs/0ofgjzo0je"},
    hit("Software engineer"),
    hit("Data Engineer at Example Company | Cosign"),
    hit("Data Engineer at General ... | Cosign"),
    {**hit(), "body": "This position has been filled."},
])
def test_rejects_non_postings(result):
    assert cosign._indexed_job(result) is None


@pytest.fixture
def index(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr("ddgs.DDGS", lambda **kwargs: client)
    return client.__enter__.return_value.text


def test_registered_source_filters_deduplicates_and_keeps_missing_facts_unknown(index, monkeypatch):
    assert _career_scraper_enabled(get_registry()["cosign"], None)
    monkeypatch.setattr(cosign, "lookup_company", lambda *args, **kwargs: None)
    monkeypatch.setattr(cosign, "lookup_verified_board", lambda name: None)
    index.return_value = [
        hit(path="jobs/0ofgjzo0je?ref=search"), hit(),
        hit("Nurse at Clinic | Cosign", "jobs/1234567890"),
    ]
    rows = finalize_scraper_jobs(cosign.search_cosign(roles=["Data Engineer"]))
    assert len(rows) == 1
    assert rows[0]["url"] == "https://cosign.co/jobs/0ofgjzo0je"
    assert rows[0]["source"] == "cosign"
    assert rows[0]["location"] == ""
    assert rows[0]["date_confidence"] == "missing"
    assert rows[0]["salary_source"] is None


def test_known_employer_links_use_each_actual_postings_location_and_pay(index, monkeypatch):
    index.return_value = [hit(), hit(path="jobs/1234567890")]
    monkeypatch.setattr(cosign, "lookup_company", lambda *a, **kw: {"ats": "lever", "slug": "acme"})
    base = {"title": "Data Engineer", "source": "lever"}
    reader = MagicMock(return_value=[
        {**base, "url": "https://jobs.lever.co/acme/1", "location": "Boston", "salary_min": 125000},
        {**base, "url": "https://jobs.lever.co/acme/2", "location": "Seattle", "salary_min": 175000},
        {**base, "url": "https://jobs.lever.co/acme/3", "title": "Principal Data Engineer"},
    ])
    monkeypatch.setattr(cosign, "board_reader", lambda ats: reader)
    rows = cosign.search_cosign(roles=["Data Engineer"])
    assert [(row["location"], row["salary_min"]) for row in rows] == [
        ("Boston", 125000), ("Seattle", 175000),
    ]
    assert all(row["source"] == "cosign" and row["url"].startswith("https://jobs.lever.co") for row in rows)
    reader.assert_called_once()


def test_source_outage_vs_empty_results_and_result_cap(index, monkeypatch):
    index.side_effect = DDGSException("Timed out")
    with pytest.raises(DDGSException, match="Timed out"):
        cosign.search_cosign()
    index.side_effect = DDGSException("No results found.")
    assert cosign.search_cosign() == []
    index.side_effect = None
    index.return_value = [hit(), hit(path="jobs/1234567890")]
    monkeypatch.setattr(cosign, "_employer_rows", lambda job, index, cache, deadline: [job])
    assert len(cosign.search_cosign(max_results=1)) == 1


def test_discovers_uncatalogued_employer_only_on_its_own_exact_ats_board(index, monkeypatch):
    monkeypatch.setattr(cosign, "lookup_company", lambda *a, **kw: None)
    monkeypatch.setattr(cosign, "lookup_verified_board", lambda name: None)
    index.side_effect = [[hit()], [
        {"href": "https://jobs.lever.co/other-firm/1"},
        {"href": "https://jobs.lever.co.fake.test/acme/2"},
        {"href": "https://job-boards.greenhouse.io/acme/jobs/123"},
    ]]
    reader = MagicMock(return_value=[{
        "url": "https://job-boards.greenhouse.io/acme/jobs/123",
        "title": "Data Engineer", "location": "San Francisco",
    }])
    monkeypatch.setattr(cosign, "board_reader", lambda ats: reader)
    rows = cosign.search_cosign(roles=["Data Engineer"])
    reader.assert_called_once_with("acme", None)
    assert rows[0]["location"] == "San Francisco"


def test_late_ic_query_gets_a_turn_before_first_role_fills_cap(index, monkeypatch):
    roles = ["Data Engineering Manager", "Analytics Manager", "Platform Manager",
             "Data Products Manager", "BI Manager", "Infrastructure Manager", "Senior Data Engineer"]
    index.side_effect = [
        [hit("Data Engineering Manager at A | Cosign"), hit("Data Engineering Manager at B | Cosign", "jobs/aaaaaaaaaa")],
        [], [], [], [], [],
        [hit("Senior Data Engineer at C | Cosign", "jobs/bbbbbbbbbb")],
    ]
    monkeypatch.setattr(cosign, "_employer_rows", lambda job, index, cache, deadline: [job])
    rows = cosign.search_cosign(roles=roles, max_results=2)
    assert [r["company"] for r in rows] == ["A", "C"]


def test_verifies_later_employers_and_reuses_evidence_after_deadline(monkeypatch):
    reader = MagicMock(return_value=[{"url": "https://jobs.lever.co/acme/1", "title": "Data Engineer"}])
    monkeypatch.setattr(cosign, "_employer_postings", reader)
    monkeypatch.setattr(cosign.time, "monotonic", lambda: 15)
    job = cosign._indexed_job(hit())
    cache = {str(i): [] for i in range(6)}
    assert cosign._employer_rows(job, None, cache, 20)[0]["url"].endswith("acme/1")
    assert cosign._employer_rows(job, None, cache, 10)[0]["url"].endswith("acme/1")
    other = {**job, "company": "Different"}
    assert cosign._employer_rows(other, None, cache, 10) == [other]
    reader.assert_called_once()
