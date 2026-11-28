"""One staffing/recruiting-company rule for pull, board, and ranking.

The setting is a hard preference. Keeping the agency vocabulary in the
pipeline alone meant old rows and aggregator rows could still re-enter the
personalized board and assistant shortlist after the pull had excluded them.

It hides agency reposts, not contract work (owner request, 2026-11-28).
Agencies are the employer of record for most W2 contracts, so a row with
stated contract terms (job_finder.employment) stays whatever the setting
says. excluded_as_staffing and staffing_exclusion_condition are the one rule.
"""

from __future__ import annotations

from job_finder.employment import CONTRACT_TYPES, is_contract


STAFFING_AGENCY_NAMES: frozenset[str] = frozenset({
    "adecco",
    "aerotek",
    "american it staff",
    "apex systems",
    "aston carter",
    "beacon hill staffing",
    "cybercoders",
    "dice staffing",
    "eleven recruiting",
    "express employment",
    "forward progress staffing",
    "harnham",
    "hays",
    "insight global",
    "jobgether",
    "jobot",
    "kelly services",
    "kforce",
    "ladders",
    "manpowergroup",
    "michael page",
    "modis",
    "motion recruitment",
    "page group",
    "phaidon international",
    "qualrecruit",
    "randstad",
    "recruiting from scratch",
    "recruiters",
    "recruitgo careers",
    "recruitlytixs hirings",
    "recruit lytixs hires",
    "recruits lab",
    "robert half",
    "signature consultants",
    "spade recruiting",
    "staffing solutions enterprises",
    "talent acquisition concepts",
    "talentbridge",
    "teksystems",
})


def is_staffing_agency(company: str | None) -> bool:
    """Return whether a company name matches a known staffing intermediary."""
    normalized = " ".join(str(company or "").casefold().split())
    return bool(normalized) and any(name in normalized for name in STAFFING_AGENCY_NAMES)


def excluded_as_staffing(company: str | None, employment_type: str | None) -> bool:
    """Whether the staffing setting drops this row: an agency, and not a contract."""
    return is_staffing_agency(company) and not is_contract(employment_type)


def staffing_exclusion_condition(model):
    """SQL twin of excluded_as_staffing: the rows the setting keeps."""
    from sqlalchemy import and_, func, or_

    company = func.lower(func.coalesce(model.company, ""))
    return or_(
        and_(*(~company.like(f"%{name}%") for name in STAFFING_AGENCY_NAMES)),
        model.employment_type.in_(CONTRACT_TYPES),
    )
