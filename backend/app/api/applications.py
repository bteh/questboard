from __future__ import annotations

import csv
import io
import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from job_finder.entry_level import is_entry_level
from job_finder.job_trust import is_direct_source
from job_finder.company_taxonomy import parse_tags
from app.models.database import get_db
from app.models.application import ApplicationRecord
from app.schemas.application import (
    ApplicationCreate,
    ApplicationListResponse,
    LocalFit,
    ProfileWorkListResponse,
    ApplicationResponse,
    ApplicationUpdate,
    FeedbackUpdate,
    StatusUpdate,
)
from app.schemas.apply import KitRequest, KitResponse, PrepareResponse
from app.services import application_service, local_agent_service
from app.services import apply_service
from app.services.fit_order import fit_sort_key, split_by_tier
from app.dependencies import (
    get_active_workspace_context,
    get_active_workspace_context_csrf,
    reject_legacy_route_in_hosted_mode,
    sanitize_profile,
    workspace_scope_id,
)

router = APIRouter(prefix="/applications", tags=["applications"])


def _sanitize_optional_profile(profile: str | None) -> str | None:
    return sanitize_profile(profile) if profile else None


def _parse_verticals(vertical: str | None) -> list[str] | None:
    """'camera' or 'career,camera' -> list; None/'' -> None (career default)."""
    if not vertical:
        return None
    return [v.strip() for v in vertical.split(",") if v.strip()]


# "entry" overlaps the ic bucket: an entry row is also an ic row, so its
# count is extra and the level counts no longer have to sum to the lane.
ENTRY_FACET = "entry"
LEVEL_FILTERS: tuple[str, ...] = local_agent_service.LEVEL_FACETS + (ENTRY_FACET,)


def _level_facet(title: str | None) -> str:
    return local_agent_service.title_level(title) or "ic"


def _is_entry(record) -> bool:
    return is_entry_level(record.job_title, getattr(record, "description", None))


def _level_counts(records: list) -> dict[str, int]:
    found = [_level_facet(record.job_title) for record in records]
    counts = {
        name: count
        for name in local_agent_service.LEVEL_FACETS
        if (count := found.count(name))
    }
    entry = sum(1 for record in records if _is_entry(record))
    if entry:
        counts[ENTRY_FACET] = entry
    return counts


def _narrow_by_level(records: list, level: str | None) -> list:
    if not level:
        return records
    if level == ENTRY_FACET:
        return [record for record in records if _is_entry(record)]
    return [record for record in records if _level_facet(record.job_title) == level]


def _narrow_by_source_category(db: Session, records: list, source_category: str | None) -> list:
    if not source_category or not records:
        return records
    shelf_ids = {
        item_id
        for (item_id,) in db.query(ApplicationRecord.id)
        .filter(ApplicationRecord.id.in_([record.id for record in records]))
        .filter(application_service.source_category_condition(ApplicationRecord, source_category))
        .all()
    }
    return [record for record in records if record.id in shelf_ids]


def _source_category_counts(db: Session, records: list) -> dict[str, int]:
    """Chip counts with the exact predicate clicking the chip will use
    (identity shelves like Startup and Crypto qualify rows from many source
    categories)."""
    if not records:
        return {}
    lane_ids = [record.id for record in records]
    counts: dict[str, int] = {}
    for category in sorted({value for value in _source_category_map().values() if value}):
        count = (
            db.query(ApplicationRecord.id)
            .filter(ApplicationRecord.id.in_(lane_ids))
            .filter(application_service.source_category_condition(ApplicationRecord, category))
            .count()
        )
        if count:
            counts[category] = count
    return counts


def _facet_counts(
    db: Session, records: list, *, source_category: str | None, level: str | None
) -> tuple[dict[str, int], dict[str, int]]:
    """Each chip row is counted with the other row's selection applied and
    only its own selection left open, so a chip never promises rows that
    clicking it hides."""
    return (
        _source_category_counts(db, _narrow_by_level(records, level)),
        _level_counts(_narrow_by_source_category(db, records, source_category)),
    )


def _source_category_map() -> dict[str, str]:
    """Lowercased source name -> its provenance category."""
    from job_finder.tools.scrapers import get_registry

    return {name.lower(): getattr(meta, "category", "") for name, meta in get_registry().items()}


def _agent_rank(record, profile_hash: str | None = None) -> int:
    """The assistant's rank for this row (1 = best) from its last run, or a big
    number so unranked rows sort after ranked ones."""
    if profile_hash is not None:
        state = local_agent_service.fit_review_state(record, profile_hash)
        if not state["current"]:
            return 10_000
        rank = state["fit"].get("rank")
        return rank if isinstance(rank, int) else 10_000
    raw = getattr(record, "agent_fit_json", "") or ""
    if not raw:
        return 10_000
    try:
        rank = json.loads(raw).get("rank")
        return rank if isinstance(rank, int) else 10_000
    except (json.JSONDecodeError, TypeError):
        return 10_000


def _declump_by_source(records: list, *, max_run: int = 3) -> list:
    """Keep the given order (recency, or the agent's rank) but never show more
    than `max_run` in a row from one source: an over-long run pulls the next
    different-source row forward. Reads coherent, without one source flooding."""
    remaining = list(records)
    out: list = []
    while remaining:
        idx = 0
        if len(out) >= max_run:
            last = (out[-1].source or "").lower()
            run = 0
            for record in reversed(out):
                if (record.source or "").lower() == last:
                    run += 1
                else:
                    break
            if run >= max_run:
                for i, record in enumerate(remaining):
                    if (record.source or "").lower() != last:
                        idx = i
                        break
        out.append(remaining.pop(idx))
    return out


def _to_response(record) -> ApplicationResponse:
    strengths = []
    gaps = []
    try:
        if record.key_strengths:
            strengths = json.loads(record.key_strengths)
    except (json.JSONDecodeError, TypeError):
        pass
    try:
        if record.key_gaps:
            gaps = json.loads(record.key_gaps)
    except (json.JSONDecodeError, TypeError):
        pass
    quest = None
    match_reasons = []
    try:
        raw_quest = getattr(record, "quest_json", "") or ""
        if raw_quest:
            parsed = json.loads(raw_quest)
            if isinstance(parsed, dict):
                quest = parsed
    except (json.JSONDecodeError, TypeError):
        pass
    try:
        raw_match_reasons = getattr(record, "match_reasons_json", "") or ""
        parsed_reasons = json.loads(raw_match_reasons) if raw_match_reasons else []
        if isinstance(parsed_reasons, list):
            match_reasons = [
                {"code": str(item.get("code", "")), "label": str(item.get("label", ""))}
                for item in parsed_reasons
                if isinstance(item, dict) and item.get("code") and item.get("label")
            ][:3]
    except (json.JSONDecodeError, TypeError):
        pass

    agent_fit = None
    try:
        raw_fit = getattr(record, "agent_fit_json", "") or ""
        if raw_fit:
            parsed_fit = json.loads(raw_fit)
            if isinstance(parsed_fit, dict) and parsed_fit.get("verdict"):
                agent_fit = {
                    "rank": parsed_fit.get("rank"),
                    "verdict": str(parsed_fit.get("verdict")),
                    "why": str(parsed_fit.get("why") or ""),
                    "caveat": str(parsed_fit.get("caveat") or ""),
                }
    except (json.JSONDecodeError, TypeError):
        pass

    return ApplicationResponse(
        id=record.id,
        agent_fit=agent_fit,
        vertical=getattr(record, "vertical", "career") or "career",
        event_start=getattr(record, "event_start", None),
        event_end=getattr(record, "event_end", None),
        is_rolling=getattr(record, "is_rolling", False) or False,
        first_quest_ok=getattr(record, "first_quest_ok", False) or False,
        quest_json=getattr(record, "quest_json", "") or "",
        quest=quest,
        job_title=record.job_title,
        company=record.company,
        location=record.location or "",
        job_url=record.job_url or "",
        source=record.source or "",
        industry_tags=parse_tags(getattr(record, "industry_tags", "[]")),
        ecosystem_tags=parse_tags(getattr(record, "ecosystem_tags", "[]")),
        description=record.description or "",
        is_remote=record.is_remote or False,
        work_type=getattr(record, "work_type", "") or "",
        employment_type=getattr(record, "employment_type", "") or "",
        salary_min=record.salary_min,
        salary_max=record.salary_max,
        salary_currency=getattr(record, "salary_currency", "") or "",
        salary_period=getattr(record, "salary_period", "") or "",
        salary_min_annualized=getattr(record, "salary_min_annualized", None),
        salary_max_annualized=getattr(record, "salary_max_annualized", None),
        salary_source=getattr(record, "salary_source", None),
        date_confidence=getattr(record, "date_confidence", None) or None,
        work_type_confidence=getattr(record, "work_type_confidence", None),
        date_posted=getattr(record, "date_posted", None) or None,
        date_updated=getattr(record, "date_updated", None) or None,
        direct_from_company=is_direct_source(getattr(record, "source", "")),
        overall_score=record.overall_score,
        technical_score=record.technical_score,
        leadership_score=record.leadership_score,
        platform_building_score=record.platform_building_score,
        comp_potential_score=record.comp_potential_score,
        company_trajectory_score=record.company_trajectory_score,
        culture_fit_score=record.culture_fit_score,
        career_progression_score=record.career_progression_score,
        recommendation=record.recommendation or "",
        score_source=getattr(record, "score_source", None),
        rank_source=getattr(record, "rank_source", None),
        match_bucket=getattr(record, "match_bucket", None),
        match_reasons=match_reasons,
        score_reasoning=record.score_reasoning or "",
        key_strengths=strengths,
        key_gaps=gaps,
        score_evidence=getattr(record, "score_evidence", None),
        funding_stage=record.funding_stage,
        total_funding=record.total_funding,
        employee_count=record.employee_count,
        company_type=getattr(record, "company_type", "") or "",
        company_intel_json=record.company_intel_json or "",
        resume_tweaks_json=record.resume_tweaks_json or "",
        evaluation_report_json=getattr(record, "evaluation_report_json", "") or "",
        cover_letter=record.cover_letter or "",
        application_method=getattr(record, "application_method", "") or "",
        profile=getattr(record, "profile", "default") or "default",
        status=record.status or "found",
        date_found=record.date_found,
        date_applied=record.date_applied,
        notes=record.notes or "",
        contact_name=record.contact_name or "",
        contact_email=record.contact_email or "",
        referral_source=record.referral_source or "",
        url_status=getattr(record, "url_status", "unknown") or "unknown",
        last_checked_at=getattr(record, "last_checked_at", None),
        user_feedback=getattr(record, "user_feedback", "") or "",
        feedback_notes=getattr(record, "feedback_notes", "") or "",
        search_run_id=getattr(record, "search_run_id", None),
        first_seen_run_id=getattr(record, "first_seen_run_id", None),
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


@router.get("", response_model=ApplicationListResponse)
def list_applications(
    status: str | None = Query(
        None,
        description="Status(es) to list, single or comma list (e.g. clipped,applied,shelved)",
    ),
    min_score: float | None = None,
    recommendation: str | None = None,
    score_source: str | None = Query(
        None,
        description="Scoring provenance: 'ai' keeps only LLM-scored rows, 'keyword' only fallback-scored rows",
    ),
    source: str | None = None,
    source_category: str | None = Query(
        None,
        description="Browse by source kind: remote | ats | startup | vc | crypto | community | jobspy | general",
    ),
    search: str | None = None,
    company_type: str | None = None,
    is_remote: bool | None = None,
    founding_only: bool = False,
    # stated contract, contract-to-hire, or temp terms (job_finder.employment)
    contract_only: bool = False,
    work_type: str | None = None,
    location: str | None = Query(
        None,
        max_length=120,
        description="Place text; keeps rows matching it plus remote/online/nationwide and rows with no stated place",
    ),
    location_strict: bool = Query(
        False,
        description='"Near me only": with a location set, keeps only rows that match the place, dropping remote/nationwide/placeless. No-op without a location',
    ),
    facet: str | None = Query(
        None,
        max_length=40,
        description=(
            "A kind's own sub-filter (a facet id from packages/kinds/kinds.json); "
            "keeps rows whose title or description carries one of the facet's terms. "
            "Resolved against vertical, so it 400s without a kind that carries it"
        ),
    ),
    salary_min: float | None = Query(
        None,
        ge=0,
        description="Annual pay floor; drops rows whose stated pay sits below it, keeps rows with no pay data",
    ),
    salary_max: float | None = Query(
        None,
        ge=0,
        description="Annual pay ceiling; drops rows whose stated pay sits above it, keeps rows with no pay data",
    ),
    salary_currency: str | None = Query(
        None,
        min_length=3,
        max_length=8,
        description="Currency of the requested annual pay bounds; unlike or unstated currencies remain eligible",
    ),
    profile: str | None = None,
    search_run_id: str | None = None,
    first_seen_run_id: str | None = None,
    include_dead: bool = Query(False, description="Include postings whose URL is confirmed dead"),
    vertical: str | None = Query(
        None,
        description="Vertical(s) to list, single or comma list; the vocabulary is packages/kinds/kinds.json. Defaults to career",
    ),
    upcoming_only: bool = Query(
        False,
        description="Drop rows whose event_start is already past; rows with no event date pass",
    ),
    first_quest_ok: bool | None = Query(
        None,
        description=(
            "true keeps only rows whose source stated a beginner-friendly signal; "
            "rows without the stated signal drop, never guessed in"
        ),
    ),
    pay_stated: bool = Query(
        False,
        description="true keeps only rows whose poster stated an amount, in any unit",
    ),
    posted_within_days: int | None = Query(
        None,
        ge=1,
        description=(
            "Keep only rows whose true post date provably falls inside the last N days; "
            "rows with no verifiable post date are dropped, never guessed in"
        ),
    ),
    found_within_days: int | None = Query(
        None,
        ge=1,
        le=365,
        description="Keep rows the board first saw in the reader's current local calendar window",
    ),
    timezone_name: str = "UTC",
    event_within_days: int | None = Query(
        None,
        ge=1,
        description=(
            "Keep only rows whose taping/session date (event_start) falls inside the next N days; "
            "rows with no event date are dropped"
        ),
    ),
    sort_by: str = "overall_score",
    sort_dir: str = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    scope: str = Query(
        "mine",
        pattern="^(mine|board)$",
        description=(
            "mine = your rows only (the log). board = the felt: in hosted "
            "mode adds the shared quest pool alongside your rows; identical "
            "to mine in local mode, where one pool serves both"
        ),
    ),
    workspace = Depends(get_active_workspace_context),
    db: Session = Depends(get_db),
):
    ws_scope = workspace_scope_id(workspace)
    try:
        items, total = application_service.get_applications(
            db,
            status=status,
            min_score=min_score,
            recommendation=recommendation,
            score_source=score_source,
            source=source,
            source_category=source_category,
            search=search,
            company_type=company_type,
            is_remote=is_remote,
            founding_only=founding_only,
            contract_only=contract_only,
            work_type=work_type,
            location=location,
            location_strict=location_strict,
            facet=facet,
            salary_min=salary_min,
            salary_max=salary_max,
            salary_currency=salary_currency,
            profile=None if ws_scope else profile,
            workspace_id=ws_scope,
            shared_quest_workspace=ws_scope if scope == "board" else None,
            search_run_id=search_run_id,
            first_seen_run_id=first_seen_run_id,
            exclude_dead=not include_dead,
            upcoming_only=upcoming_only,
            first_quest_ok=first_quest_ok,
            pay_stated=pay_stated,
            posted_within_days=posted_within_days,
            found_within_days=found_within_days,
            timezone_name=timezone_name,
            event_within_days=event_within_days,
            sort_by=sort_by,
            sort_dir=sort_dir,
            page=page,
            page_size=page_size,
            verticals=_parse_verticals(vertical),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ApplicationListResponse(
        items=[_to_response(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/profile-work", response_model=ProfileWorkListResponse)
def list_profile_work(
    search: str | None = Query(None, max_length=120),
    location: str | None = Query(None, max_length=120),
    location_strict: bool = False,
    salary_min: float | None = Query(None, ge=0),
    salary_max: float | None = Query(
        None,
        ge=0,
        description="Annual pay ceiling; drops rows whose stated pay sits above it, keeps rows with no pay data",
    ),
    salary_currency: str | None = Query(
        None,
        min_length=3,
        max_length=8,
        description="Currency of the requested annual pay bounds; unlike or unstated currencies remain eligible",
    ),
    is_remote: bool | None = None,
    founding_only: bool = False,
    # stated contract, contract-to-hire, or temp terms (job_finder.employment)
    contract_only: bool = False,
    posted_within_days: int | None = Query(None, ge=1, le=365),
    found_within_days: int | None = Query(
        None,
        ge=1,
        le=365,
        description="Keep rows the board first saw in the reader's current local calendar window",
    ),
    timezone_name: str = "UTC",
    source_category: str | None = Query(
        None,
        description="Browse by source kind: remote | ats | startup | vc | crypto | community | jobspy | general",
    ),
    level: str | None = Query(
        None,
        description="Narrow to one level: ic | lead | manager | director | vp | chief | entry",
    ),
    sort_by: str = "date_found",
    page: int = Query(1, ge=1),
    page_size: int = Query(24, ge=1, le=50),
    workspace = Depends(get_active_workspace_context),
    db: Session = Depends(get_db),
):
    """Return profile-role candidates for the local Work board.

    This is deterministic candidate retrieval, not a resume-fit score. The
    user's connected agent owns requirement-level judgment after retrieval.
    """

    # Unit-level callers invoke route functions directly, where FastAPI's
    # Query default is not resolved into None. Keep the service boundary typed.
    if not isinstance(salary_currency, str):
        salary_currency = None
    if not isinstance(level, str):
        level = None

    reject_legacy_route_in_hosted_mode(
        "Profile Work retrieval is available through the local Questboard app"
    )
    if sort_by not in {"date_found", "rank"}:
        raise HTTPException(status_code=400, detail="sort_by must be date_found or rank")
    if level is not None and level not in LEVEL_FILTERS:
        raise HTTPException(
            status_code=400,
            detail="level must be one of " + ", ".join(LEVEL_FILTERS),
        )
    workspace_id = workspace.workspace.id if workspace is not None else None
    profile = local_agent_service.career_preferences(db, workspace_id)
    profile_hash = local_agent_service.fit_profile_hash(db, workspace_id)
    preferences = profile.get("preferences") or {}
    exclude_staffing_agencies = bool(
        preferences.get("exclude_staffing_agencies", True)
    )
    configured_roles = local_agent_service.clean_terms(preferences.get("roles"))
    if not configured_roles:
        return ProfileWorkListResponse(
            items=[],
            total=0,
            page=page,
            page_size=page_size,
            profile_configured=False,
            resume_available=bool(profile.get("resume", {}).get("available")),
            retrieval_note="Add target roles to your local profile before browsing Work.",
        )

    # ONE eligible pool: the saved lane (roles, place, pay floor, freshness,
    # staffing). Every chip and toolbar value below only narrows it. Source
    # chips used to switch into an unfiltered browse of the whole inventory
    # with the saved floor and roles silently off; the 2026-08-14 board showed
    # a Startups shelf full of founding sales and design roles to a data
    # engineering search, which reads as noise, not discovery.
    payload = local_agent_service.search_work(
        db,
        # The human board browses and paginates the full in-lane set. The
        # connected-agent tool keeps its own compact 50-row sweep. Build
        # the SAVED lane first; toolbar filters intersect it below rather
        # than replacing saved pay/place/freshness with weaker values.
        browse_all=True,
        use_saved_preferences=True,
        workspace_id=workspace_id,
    )
    candidate_ids = [row["opportunity_id"] for row in payload["results"]]
    freshness_bases = {
        row["opportunity_id"]: row.get("freshness_basis") for row in payload["results"]
    }
    records_by_id = {
        record.id: record
        for record in db.query(ApplicationRecord)
        .filter(ApplicationRecord.id.in_(candidate_ids))
        .all()
    } if candidate_ids else {}
    ordered = [records_by_id[item_id] for item_id in candidate_ids if item_id in records_by_id]

    # Every temporary toolbar value is an additional predicate on the lane's
    # ids, never a replacement for the saved search. This prevents a lower pay
    # floor, longer date window, or different city from silently broadening
    # what pull/ranking considered, on shelves exactly as on My roles.
    if ordered:
        ordered_ids = [record.id for record in ordered]
        view_query = db.query(ApplicationRecord.id).filter(
            ApplicationRecord.id.in_(ordered_ids)
        )
        for condition in application_service.board_filter_conditions(
            ApplicationRecord,
            search=search,
            location=location or None,
            location_strict=bool(location and location_strict),
            salary_min=salary_min,
            salary_max=salary_max,
            salary_currency=salary_currency,
            is_remote=is_remote,
            founding_only=founding_only,
            contract_only=contract_only,
            exclude_staffing_agencies=exclude_staffing_agencies,
            posted_within_days=posted_within_days,
            found_within_days=found_within_days,
            timezone_name=timezone_name,
        ):
            view_query = view_query.filter(condition)
        visible_ids = {item_id for (item_id,) in view_query.all()}
        ordered = [record for record in ordered if record.id in visible_ids]

    # Chip counts over the same narrowed lane the rows come from; the
    # cross-facet rule lives in _facet_counts.
    category_counts, level_counts = _facet_counts(
        db, ordered, source_category=source_category, level=level
    )
    ordered = _narrow_by_level(
        _narrow_by_source_category(db, ordered, source_category), level
    )

    # Coherent global order BEFORE pagination: current ranked picks (verdict
    # tier, then rank, per fit_order), reviewed non-skips without an integer
    # rank, unreviewed/stale rows, then skips. The old two-way split treated a skip (rank=None) as ordinary unranked, so
    # folded-away skips consumed page one while useful unreviewed rows waited on
    # later pages. Declump each segment without crossing its semantic boundary.
    fit_states = {
        record.id: local_agent_service.fit_review_state(record, profile_hash)
        for record in ordered
    }
    def _verdict(record) -> str | None:
        return fit_states[record.id]["fit"].get("verdict")

    ranked = sorted(
        (
            record
            for record in ordered
            if fit_states[record.id]["current"]
            and _verdict(record) != "skip"
            and _agent_rank(record, profile_hash) < 10_000
        ),
        key=lambda record: fit_sort_key(_verdict(record), _agent_rank(record, profile_hash)),
    )
    reviewed_unranked = [
        record
        for record in ordered
        if fit_states[record.id]["current"]
        and fit_states[record.id]["fit"].get("verdict") != "skip"
        and _agent_rank(record, profile_hash) >= 10_000
    ]
    unreviewed = [record for record in ordered if not fit_states[record.id]["current"]]
    if sort_by == "date_found":
        unreviewed.sort(key=lambda record: record.date_found or datetime.min, reverse=True)
    skips = [
        record
        for record in ordered
        if fit_states[record.id]["current"]
        and fit_states[record.id]["fit"].get("verdict") == "skip"
    ]
    ordered = (
        [
            record
            for tier in split_by_tier(ranked, _verdict)
            for record in _declump_by_source(tier, max_run=3)
        ]
        + _declump_by_source(reviewed_unranked, max_run=3)
        + _declump_by_source(unreviewed, max_run=3)
        + _declump_by_source(skips, max_run=3)
    )
    reviewed_count = len(ranked) + len(reviewed_unranked) + len(skips)
    ranked_count = len(ranked) + len(reviewed_unranked)
    skipped_count = len(skips)

    total = len(ordered)
    offset = (page - 1) * page_size
    page_records = ordered[offset : offset + page_size]
    places = preferences.get("preferred_places") or []
    jurisdiction_configured = bool(payload["filters_applied"].get("location")) or any(
        str(place.get("country_code") or place.get("country") or "").strip()
        for place in places
        if isinstance(place, dict)
    )
    # Fast offline skill-coverage hint on every row (instant, no LLM).
    skill_terms = local_agent_service.clean_terms(preferences.get("keywords"))
    pay_floor = payload["filters_applied"].get("effective_compensation_floor")
    pay_currency = payload["filters_applied"].get("compensation_currency")
    page_items: list[ApplicationResponse] = []
    for record in page_records:
        resp = _to_response(record)
        resp.freshness_basis = freshness_bases.get(record.id)
        resp.pay_note = application_service.stated_pay_note(record, pay_floor, pay_currency)
        if not fit_states[record.id]["current"]:
            # A resume, preference, or posting change invalidates the old
            # judgment immediately; the next incremental run will replace it.
            resp.agent_fit = None
        coverage = local_agent_service.local_relevance(record, skill_terms)
        if coverage:
            resp.local_fit = LocalFit(**coverage)
        page_items.append(resp)
    return ProfileWorkListResponse(
        items=page_items,
        total=total,
        page=page,
        page_size=page_size,
        profile_configured=True,
        resume_available=bool(profile.get("resume", {}).get("available")),
        jurisdiction_configured=jurisdiction_configured,
        candidate_queries=payload["candidate_queries"],
        filters_applied=payload["filters_applied"],
        ranking_owner=payload["ranking_owner"],
        reviewed_count=reviewed_count,
        ranked_count=ranked_count,
        skipped_count=skipped_count,
        unreviewed_count=len(unreviewed),
        source_categories=category_counts,
        levels=level_counts,
        retrieval_note=(
            "Target-role candidates only. Use your connected agent for "
            "requirement-by-requirement resume fit."
        ),
    )


@router.post("", response_model=ApplicationResponse, status_code=201)
def create_application(
    body: ApplicationCreate,
    workspace = Depends(get_active_workspace_context_csrf),
    db: Session = Depends(get_db),
):
    """Manually add a job application or a personal log quest."""
    try:
        record = application_service.create_application(
            db,
            body,
            workspace_id=workspace_scope_id(workspace),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return _to_response(record)


@router.get("/export/csv")
def export_csv(
    status: str | None = None,
    min_score: float | None = None,
    recommendation: str | None = None,
    source: str | None = None,
    search: str | None = None,
    company_type: str | None = None,
    is_remote: bool | None = None,
    work_type: str | None = None,
    profile: str | None = None,
    sort_by: str = "overall_score",
    sort_dir: str = "desc",
    workspace = Depends(get_active_workspace_context),
    db: Session = Depends(get_db),
):
    """Export filtered applications as CSV."""
    items, _ = application_service.get_applications(
        db,
        status=status,
        min_score=min_score,
        recommendation=recommendation,
        source=source,
        search=search,
        company_type=company_type,
        is_remote=is_remote,
        work_type=work_type,
        profile=None if workspace_scope_id(workspace) else profile,
        workspace_id=workspace_scope_id(workspace),
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=1,
        page_size=10000,
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Company", "Title", "Score", "Recommendation", "Scored by", "Status", "URL"])
    for r in items:
        writer.writerow([
            r.company,
            r.job_title,
            r.overall_score or "",
            r.recommendation or "",
            # provenance travels with the label: a keyword-scale STRONG_APPLY
            # must not read as AI-grade confidence in a spreadsheet
            getattr(r, "score_source", None) or "",
            r.status or "found",
            r.job_url or "",
        ])

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=job_applications.csv"},
    )


@router.get("/{app_id}", response_model=ApplicationResponse)
def get_application(
    app_id: int,
    workspace = Depends(get_active_workspace_context),
    db: Session = Depends(get_db),
):
    record = application_service.get_application(
        db,
        app_id,
        workspace_id=workspace_scope_id(workspace),
    )
    if not record:
        raise HTTPException(status_code=404, detail="Application not found")
    return _to_response(record)


@router.patch("/{app_id}", response_model=ApplicationResponse)
def update_application(
    app_id: int,
    update: ApplicationUpdate,
    workspace = Depends(get_active_workspace_context_csrf),
    db: Session = Depends(get_db),
):
    record = application_service.update_application(
        db,
        app_id,
        workspace_id=workspace_scope_id(workspace),
        allow_quest_clone=True,
        **update.model_dump(exclude_unset=True),
    )
    if not record:
        raise HTTPException(status_code=404, detail="Application not found")
    return _to_response(record)


@router.patch("/{app_id}/status", response_model=ApplicationResponse)
def update_status(
    app_id: int,
    body: StatusUpdate,
    workspace = Depends(get_active_workspace_context_csrf),
    db: Session = Depends(get_db),
):
    kwargs = {"status": body.status}
    if body.notes:
        kwargs["notes"] = body.notes
    record = application_service.update_application(
        db,
        app_id,
        workspace_id=workspace_scope_id(workspace),
        allow_quest_clone=True,
        **kwargs,
    )
    if not record:
        raise HTTPException(status_code=404, detail="Application not found")
    return _to_response(record)


@router.patch("/{app_id}/feedback", response_model=ApplicationResponse)
def update_feedback(
    app_id: int,
    body: FeedbackUpdate,
    workspace = Depends(get_active_workspace_context_csrf),
    db: Session = Depends(get_db),
):
    """Record a thumbs up/down (or clear) on a job."""
    kwargs: dict = {"user_feedback": body.feedback}
    if body.notes is not None:
        kwargs["feedback_notes"] = body.notes
    record = application_service.update_application(
        db,
        app_id,
        workspace_id=workspace_scope_id(workspace),
        allow_quest_clone=True,
        **kwargs,
    )
    if not record:
        raise HTTPException(status_code=404, detail="Application not found")
    return _to_response(record)


@router.delete("/{app_id}")
def delete_application(
    app_id: int,
    workspace = Depends(get_active_workspace_context_csrf),
    db: Session = Depends(get_db),
):
    deleted = application_service.delete_application(
        db,
        app_id,
        workspace_id=workspace_scope_id(workspace),
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Application not found")
    return {"deleted": True}


class CheckUrlsRequest(BaseModel):
    ids: list[int] | None = None
    limit: int = Field(default=100, ge=1, le=500)


@router.post("/check-urls")
def check_urls(
    payload: CheckUrlsRequest | None = None,
    workspace = Depends(get_active_workspace_context_csrf),
    db: Session = Depends(get_db),
):
    """Check if job posting URLs are still live. Updates url_status in DB."""
    body = payload or CheckUrlsRequest()
    return application_service.check_urls(
        db,
        ids=body.ids,
        limit=body.limit,
        workspace_id=workspace_scope_id(workspace),
    )


@router.post("/deduplicate")
def deduplicate_applications(
    profile: str | None = None,
    workspace = Depends(get_active_workspace_context_csrf),
    db: Session = Depends(get_db),
):
    """Merge cross-source duplicate applications in the database.

    Groups records by normalized (company + title) and merges duplicates,
    keeping the record with the richest data and deleting the rest.
    Returns the number of duplicate records removed.
    """
    from job_finder.pipeline import (
        _descriptions_look_duplicate,
        _normalize_company,
        _normalize_location,
        _normalize_title,
    )

    profile = _sanitize_optional_profile(profile)
    from job_finder.models.database import scoped_applications
    from app.models.application import ApplicationRecord

    # Career rows only: two quests from the same org with the same title are
    # different sessions, not duplicates, and must never be merged away.
    query = scoped_applications(db.query(ApplicationRecord))
    if workspace:
        query = query.filter(ApplicationRecord.workspace_id == workspace.workspace.id)
    elif profile:
        query = query.filter(ApplicationRecord.profile == profile)
    all_records = query.all()

    # Group by normalized (company, title, location) so distinct openings survive.
    groups: dict[str, list] = {}
    for rec in all_records:
        co = _normalize_company(rec.company or "")
        ti = _normalize_title(rec.job_title or "")
        loc = _normalize_location(rec.location or "")
        if not co or not ti or not loc:
            continue
        key = f"{co}||{ti}||{loc}"
        groups.setdefault(key, []).append(rec)

    removed = 0
    for key, group in groups.items():
        if len(group) <= 1:
            continue

        clusters: list[list] = []
        for rec in group:
            placed = False
            for cluster in clusters:
                if _descriptions_look_duplicate(
                    rec.description or "",
                    cluster[0].description or "",
                ):
                    cluster.append(rec)
                    placed = True
                    break
            if not placed:
                clusters.append([rec])

        for cluster in clusters:
            if len(cluster) <= 1:
                continue

            def _richness(rec):
                desc_len = len(rec.description or "")
                has_salary = 1 if (rec.salary_min or rec.salary_max) else 0
                has_score = 1 if rec.overall_score else 0
                score = rec.overall_score or 0
                has_cover = 1 if rec.cover_letter else 0
                has_intel = 1 if rec.company_intel_json else 0
                has_status = 1 if rec.status and rec.status != "found" else 0
                return (has_status, has_cover, has_intel, has_salary, has_score, score, desc_len)

            cluster.sort(key=_richness, reverse=True)
            keeper = cluster[0]

            for dup in cluster[1:]:
                if not keeper.salary_min and dup.salary_min:
                    keeper.salary_min = dup.salary_min
                if not keeper.salary_max and dup.salary_max:
                    keeper.salary_max = dup.salary_max
                if not keeper.cover_letter and dup.cover_letter:
                    keeper.cover_letter = dup.cover_letter
                if not keeper.company_intel_json and dup.company_intel_json:
                    keeper.company_intel_json = dup.company_intel_json
                if not keeper.resume_tweaks_json and dup.resume_tweaks_json:
                    keeper.resume_tweaks_json = dup.resume_tweaks_json
                if dup.overall_score and (not keeper.overall_score or dup.overall_score > keeper.overall_score):
                    keeper.overall_score = dup.overall_score
                    keeper.technical_score = dup.technical_score
                    keeper.leadership_score = dup.leadership_score
                    keeper.platform_building_score = dup.platform_building_score
                    keeper.comp_potential_score = dup.comp_potential_score
                    keeper.company_trajectory_score = dup.company_trajectory_score
                    keeper.culture_fit_score = dup.culture_fit_score
                    keeper.career_progression_score = dup.career_progression_score
                    keeper.recommendation = dup.recommendation
                    keeper.score_reasoning = dup.score_reasoning
                    keeper.key_strengths = dup.key_strengths
                    keeper.key_gaps = dup.key_gaps
                if len(dup.description or "") > len(keeper.description or ""):
                    keeper.description = dup.description
                db.delete(dup)
                removed += 1

    if removed > 0:
        db.commit()

    return {"removed": removed, "message": f"Merged {removed} duplicate records"}


@router.post("/purge-locations")
def purge_non_matching_locations(
    profile: str | None = None,
):
    """Delete saved jobs that don't match the profile's location preferences.

    Remote jobs are always kept. Only onsite/hybrid jobs outside preferred
    states/cities are removed. Auto-derives from search locations if no
    explicit location_preferences section is configured.
    """
    reject_legacy_route_in_hosted_mode("Legacy profile cleanup routes are disabled in hosted mode")
    profile = _sanitize_optional_profile(profile)
    from job_finder.pipeline import _load_search_config
    from job_finder.models.database import (
        init_db,
        purge_non_matching_locations as _purge,
    )

    config = _load_search_config(profile)
    loc_prefs = config.get("location_preferences", {})

    if loc_prefs.get("filter_enabled", False):
        pref_locations = loc_prefs.get("preferred_locations", [])
        pref_states = loc_prefs.get("preferred_states", [])
        pref_cities = loc_prefs.get("preferred_cities", [])
        remote_only = loc_prefs.get("remote_only", False)
        include_remote = loc_prefs.get("include_remote", True)
    else:
        # Auto-derive from search locations
        from job_finder.company_classifier import parse_location
        pref_locations = [
            loc for loc in config.get("locations", [])
            if loc.lower() not in ("remote", "united states", "usa", "us", "anywhere")
        ]
        pref_states = []
        pref_cities = []
        remote_only = False
        include_remote = any(
            loc.lower() in ("remote", "united states", "usa", "us", "anywhere")
            for loc in config.get("locations", [])
        )
        for loc in config.get("locations", []):
            if loc.lower() in ("remote", "united states", "usa", "us", "anywhere"):
                continue
            parsed = parse_location(loc)
            if parsed["state"] and parsed["state"] not in pref_states:
                pref_states.append(parsed["state"])
            if parsed["city"] and parsed["city"] not in pref_cities:
                pref_cities.append(parsed["city"])

    if not pref_locations and not pref_states and not pref_cities and include_remote and not remote_only:
        return {"purged": 0, "message": "No location preferences configured"}

    init_db()
    purged = _purge(
        preferred_states=pref_states,
        preferred_cities=pref_cities,
        preferred_locations=pref_locations,
        include_remote=include_remote,
        remote_only=remote_only,
        profile=profile,
    )
    return {"purged": purged, "message": f"Removed {purged} jobs outside preferred locations"}


@router.post("/purge-all")
def purge_all_applications(
    profile: str | None = None,
    confirm: bool = Query(False, description="Must be true to confirm purge"),
    workspace = Depends(get_active_workspace_context_csrf),
    db: Session = Depends(get_db),
):
    """Delete all saved applications. Requires confirm=true as a safety check."""
    profile = _sanitize_optional_profile(profile)
    if not confirm:
        return {"purged": 0, "message": "Pass ?confirm=true to confirm deletion"}

    from app.models.application import ApplicationRecord

    # Personal quests are the user's own writing, not scraped applications;
    # the ledger's clear-all never deletes them.
    query = db.query(ApplicationRecord).filter(ApplicationRecord.vertical != "personal")
    if workspace:
        query = query.filter(ApplicationRecord.workspace_id == workspace.workspace.id)
    elif profile:
        query = query.filter(ApplicationRecord.profile == profile)
    count = query.count()
    query.delete()
    db.commit()
    return {"purged": count, "message": f"Deleted {count} applications"}


@router.post("/backfill-scores")
def backfill_scores(
    profile: str = "default",
):
    """Trigger scoring backfill for unscored jobs.

    Scores all DB records that have NULL overall_score using keyword-based
    scoring (no LLM required). Returns the number of records scored.
    """
    reject_legacy_route_in_hosted_mode("Legacy profile scoring routes are disabled in hosted mode")
    profile = sanitize_profile(profile)
    from job_finder.models.database import (
        init_db,
        backfill_scores as _backfill,
    )

    init_db()
    scored = _backfill(profile=profile if profile != "default" else None)
    return {"scored": scored, "message": f"Backfilled scores for {scored} jobs"}


def _reject_non_career_row(db: Session, app_id: int, workspace) -> None:
    """400 loudly when auto-apply machinery is pointed at a quest row.

    Cover letters, resume tweaks, and ATS submission only make sense for
    career applications; a quest row (camera/study/lens/party) reaching this
    path is a frontend bug, not a 404.
    """
    record = application_service.get_application(
        db, app_id, workspace_id=workspace_scope_id(workspace),
    )
    if record and (getattr(record, "vertical", "career") or "career") != "career":
        raise HTTPException(
            status_code=400,
            detail="Prepare/apply is career-only; this is a quest row",
        )


@router.post("/{app_id}/prepare", response_model=PrepareResponse)
def prepare_application(
    app_id: int,
    profile: str = "default",
    workspace = Depends(get_active_workspace_context_csrf),
    db: Session = Depends(get_db),
):
    """Prepare application materials (cover letter, resume tweaks) and detect ATS.

    Generates missing materials via LLM when available and saves them to the DB.
    """
    profile = sanitize_profile(profile)
    _reject_non_career_row(db, app_id, workspace)
    result = apply_service.prepare_application(
        db, app_id, profile=profile,
        workspace_id=workspace_scope_id(workspace),
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return PrepareResponse(**result)


@router.post("/{app_id}/apply", response_model=KitResponse)
def application_kit(
    app_id: int,
    body: KitRequest,
    profile: str = "default",
    workspace = Depends(get_active_workspace_context_csrf),
    db: Session = Depends(get_db),
):
    """The application kit: everything prefilled for the detected ATS.

    Questboard never transmits an application (docs/anti-slop.md); the
    human sends it at apply_url, then marks the row applied.
    """
    profile = sanitize_profile(profile)
    _reject_non_career_row(db, app_id, workspace)
    result = apply_service.build_application_kit(
        db,
        app_id,
        cover_letter=body.cover_letter,
        profile=profile,
        workspace_id=workspace_scope_id(workspace),
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return KitResponse(**result)
