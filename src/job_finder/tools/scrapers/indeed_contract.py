"""Contract roles for the user's saved roles (career lane) via JobSpy Indeed.

Owner request, 2026-11-28: contract work is often easier to land than a
full-time role and can convert, so Find Work should surface it for the
saved roles, near the saved places and remote. Live probe that day: Indeed's
own contract filter answered 32 remote "data engineer" contracts and 4 "IT
support" contracts near Covina; LinkedIn ignored the filter (full-time rows,
no job type) and ZipRecruiter returned 403, so Indeed alone carries it.

Indeed ignores the job-type filter whenever a posted-within window is set,
so the window is applied here on date_posted, as in indeed_parttime. A row
stays only when job_finder.employment reads stated contract terms in it;
the pipeline's role, level, place, and pay gates then run as for any
career row. Hourly pay annualizes at 2,080 hours like every JobSpy row.
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from job_finder.employment import employment_type_for_job
from job_finder.place_areas import search_places
from job_finder.role_bounds import TITLE_LEVELS, title_level
from job_finder.tools.scrapers._registry import register_scraper
from job_finder.tools.scrapers._utils import _parse_posted_date, publish_partial

logger = logging.getLogger(__name__)

SOURCE = "indeed-contract"

# Saved roles lead the (possibly AI-expanded) role list; the first few are
# the user's own titles. Each costs one Indeed call per place.
MAX_ROLES = 6
DISTANCE_MILES = 25
_MIN_MAX_DAYS = 7
_PER_TERM = 50
RESULT_CEILING = 300
_WORKERS = 4
_TERM_TIMEOUT_S = 30.0
# run_scrapers stops waiting at 100s: no new search starts after 80s, and
# none may run past 95s
_TOTAL_BUDGET_S = 80.0
_HARD_STOP_S = 95.0

_REMOTE_WORDS = {"remote", "anywhere", "online"}


def _too_old(row: dict, cutoff: datetime) -> bool:
    posted = _parse_posted_date(row.get("date_posted"))
    if posted is None:
        return False
    if posted.tzinfo is None:
        posted = posted.replace(tzinfo=timezone.utc)
    return posted < cutoff


def filter_rows(
    rows: list[dict],
    max_results: int,
    max_days_old: int = _MIN_MAX_DAYS,
    now: datetime | None = None,
) -> list[dict]:
    """Keep recent rows that state contract terms, drop repeats across searches."""
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=max_days_old)
    results: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        if len(results) >= max_results:
            break
        url = str(row.get("url") or "").strip()
        title = str(row.get("title") or "").strip()
        if not url or not title or _too_old(row, cutoff):
            continue
        kind = employment_type_for_job(row)
        if not kind:
            continue
        key = "|".join(
            str(row.get(field) or "").strip().lower() for field in ("company", "title", "location")
        )
        if url in seen or key in seen:
            continue
        seen.update((url, key))
        results.append({**row, "source": SOURCE, "employment_type": kind})
    return results


def _contract_search_order(role: str) -> int:
    """Individual-contributor titles first, then lead, manager, and up.

    Contract postings are nearly all IC work. The owner's saved roles list
    eight manager/director titles before "Lead Data Engineer" and "Staff Data
    Engineer", so taking the first few in saved order searched only titles
    contracts are almost never posted under. Ties keep the saved order.
    """
    level = title_level(role)
    return 0 if level is None else 1 + TITLE_LEVELS.index(level)


def search_tasks(roles: list[str], locations: list[str]) -> list[tuple[str, str, int | None, bool]]:
    """(role, location, radius, remote) Indeed calls: each role at each place."""
    by_key: dict[str, str] = {}
    for role in roles:
        term = " ".join(str(role or "").split())
        if term:
            by_key.setdefault(term.casefold(), term)
    terms = sorted(by_key.values(), key=_contract_search_order)[:MAX_ROLES]
    places: list[tuple[str, int | None, bool]] = []
    for loc in locations:
        where = (loc or "").strip()
        if not where:
            continue
        if where.lower() in _REMOTE_WORDS:
            places.append(("USA", None, True))
            continue
        places.extend((anchor, radius, False) for anchor, radius in search_places(where))
    places = list(dict.fromkeys(places))
    return [(term, where, radius, remote) for term in terms for where, radius, remote in places]


@register_scraper(
    name=SOURCE,
    display_name="Indeed contract roles",
    url="https://www.indeed.com",
    description="Contract, contract-to-hire, and temp openings for your saved roles, near you and remote",
    category="jobspy",
    kind="career",
    enabled_by_default=True,
    stale_after_days=14,
    allowed_url_hosts=("indeed.com",),
    result_ceiling=RESULT_CEILING,
)
def search_indeed_contract(
    roles: list[str] | None = None,
    max_results: int = RESULT_CEILING,
    locations: list[str] | None = None,
    max_days_old: int | None = None,
    partial_sink: list[dict] | None = None,
    **kwargs,
) -> list[dict]:
    """Search Indeed's contract filter for each saved role at each saved place."""
    tasks = search_tasks(roles or [], locations or [])
    if not tasks:
        logger.info("indeed-contract: no saved roles or places, skipped")
        return []

    from job_finder.tools.job_search_tool import search_jobs

    days = max(max_days_old or 0, _MIN_MAX_DAYS)
    started = time.monotonic()

    def _fetch(task: tuple[str, str, int | None, bool]) -> list[dict]:
        term, where, radius, remote = task
        elapsed = time.monotonic() - started
        if elapsed > _TOTAL_BUDGET_S:
            logger.info("indeed-contract: time budget spent before %r in %s", term, where)
            return []
        rows = search_jobs(
            search_term=term,
            location=where,
            results_wanted=_PER_TERM,
            hours_old=None,
            is_remote=True if remote else None,
            boards=["indeed"],
            distance=None if remote else (radius or DISTANCE_MILES),
            job_type="contract",
            scrape_timeout=max(1.0, min(_TERM_TIMEOUT_S, _HARD_STOP_S - elapsed)),
        )
        publish_partial(partial_sink, filter_rows(rows, max_results, days))
        return rows

    with ThreadPoolExecutor(max_workers=min(_WORKERS, len(tasks))) as pool:
        per_task = list(pool.map(_fetch, tasks))

    raw = [row for rows in per_task for row in rows]
    results = filter_rows(raw, max_results, days)
    logger.info("indeed-contract: %d of %d rows state contract terms", len(results), len(raw))
    return results
