"""Find indexed Cosign postings without crawling Cosign's website.

Cosign documents member OAuth for job search. Its anonymous directory API
only lists people and companies. This source reads public search results
and, for known employers, their own supported ATS feeds.
"""

from __future__ import annotations

import logging
import re
import time
from collections import deque
from collections.abc import Iterator
from html import unescape

from job_finder.config.company_catalog import lookup_company, lookup_verified_board
from job_finder.dedup import company_key
from job_finder.tools.scrapers._ats_discovery import extract_slug
from job_finder.tools.scrapers._board_probe import PROBES, board_reader
from job_finder.tools.scrapers._registry import register_scraper
from job_finder.tools.scrapers._utils import _match_roles, publish_partial

logger = logging.getLogger(__name__)

_JOB_URL = re.compile(r"https://(?:www\.)?cosign\.co/jobs/([a-z0-9]{10})/?(?:[?#].*)?")
_EMPLOYER_LOOKUP_SECONDS = 55


def _indexed_job(hit: dict) -> dict | None:
    link = _JOB_URL.fullmatch(hit.get("href") or "")
    label = unescape(hit.get("title") or "").strip()
    # The index also carries the site's generic loading skeleton and titles
    # clipped before the employer's name. Neither identifies an opening.
    if not link or not label.endswith(" | Cosign"):
        return None
    title, separator, company = label.removesuffix(" | Cosign").rpartition(" at ")
    title, company = title.strip(), company.strip()
    if not separator or not title or not company or company.casefold() == "example company":
        return None
    if "…" in label or "..." in label:
        return None
    snippet = unescape(hit.get("body") or "").strip()
    if any(phrase in snippet.casefold() for phrase in (
        "this job is no longer available", "this position has been filled",
        "no longer accepting applications",
    )):
        return None
    if snippet.startswith("Join a team building useful software."):
        snippet = ""
    return {
        "source": "cosign",
        "title": title,
        "company": company,
        "url": f"https://cosign.co/jobs/{link[1]}",
        "description": snippet,
        "location": "",
    }


def _employer_postings(job: dict, index) -> list[dict]:
    company = job["company"]
    board = lookup_company(company, partial=False) or lookup_verified_board(company)
    if board and board["ats"] in PROBES:
        return board_reader(board["ats"])(board["slug"], None)
    # New employers need not already appear in Questboard's catalog. Accept
    # only a supported ATS host with an exact employer slug, and let its own
    # live board establish which postings and locations are available.
    employer_key = company_key(company)
    if not employer_key:
        return []
    hits = index.text(f'"{job["title"]}" "{company}" jobs', backend="yahoo", max_results=7)
    for hit in hits:
        for ats in PROBES:
            slug = extract_slug(ats, hit.get("href") or "")
            if slug and company_key(slug) == employer_key:
                return board_reader(ats)(slug, None)
    return []


def _employer_rows(
    job: dict, index, cache: dict[str, list[dict]], deadline: float,
) -> list[dict]:
    """Use live employer links and fields when an exact title is available."""
    company = job["company"]
    if company not in cache:
        if time.monotonic() >= deadline:
            return [job]
        try:
            cache[company] = _employer_postings(job, index)
        except Exception as exc:
            logger.info("Cosign employer lookup unavailable for %s: %s", company, exc)
            cache[company] = []
    # A title can resolve to multiple live requisitions in different cities.
    # Each keeps its employer URL, so fields never cross between openings.
    return [
        {**row, "company": company, "source": "cosign"}
        for row in cache[company]
        if row.get("url") and row["title"].strip().casefold() == job["title"].casefold()
    ] or [job]


@register_scraper(
    name="cosign",
    display_name="Cosign",
    url="https://cosign.co/jobs",
    description="Publicly indexed Cosign jobs, with employer posting details when available",
    category="general",
    kind="career",
    stale_after_days=7,
)
def search_cosign(
    roles: list[str] | None = None,
    max_results: int = 50,
    match_mode: str = "all_significant",
    include_founding: bool = True,
    partial_sink: list[dict] | None = None,
    **kwargs,
) -> list[dict]:
    from ddgs import DDGS
    from ddgs.exceptions import DDGSException

    if max_results <= 0:
        return []
    queries = dict.fromkeys(role.strip() for role in roles or [] if role.strip())
    rows: dict[str, dict] = {}
    seen_links: set[str] = set()
    employer_boards: dict = {}
    lookup_deadline = time.monotonic() + _EMPLOYER_LOOKUP_SECONDS
    completed = 0
    last_error = None
    with DDGS(timeout=5) as index:
        def rows_for_role(role: str) -> Iterator[dict]:
            nonlocal completed, last_error
            try:
                # DDGS auto-selection often skips the Yahoo index, which
                # carries individual Cosign detail pages and their titles.
                hits = index.text(
                    f"site:cosign.co/jobs/ {role}".strip(), backend="yahoo", max_results=25,
                )
            except DDGSException as exc:
                if str(exc).casefold().rstrip(".") == "no results found":
                    completed += 1
                else:
                    logger.warning("Cosign index search failed: %s", exc)
                    last_error = exc
                return
            completed += 1
            for hit in hits:
                job = _indexed_job(hit)
                if not job or job["url"] in seen_links:
                    continue
                seen_links.add(job["url"])
                if not _match_roles(
                    job["title"], roles, match_mode=match_mode, include_founding=include_founding,
                ):
                    continue
                yield from _employer_rows(job, index, employer_boards, lookup_deadline)

        # Share the result budget across the requested roles. In particular,
        # a list starting with management titles can still reach its IC titles.
        searches = deque(rows_for_role(role) for role in queries or [""])
        while searches and len(rows) < max_results:
            search = searches.popleft()
            row = next(search, None)
            if row is not None:
                searches.append(search)
                if row["url"] not in rows:
                    rows[row["url"]] = row
                    publish_partial(partial_sink, [row])
    if not completed and last_error is not None:
        raise last_error
    return list(rows.values())
