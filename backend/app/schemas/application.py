from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ApplicationBase(BaseModel):
    job_title: str
    company: str
    location: str = ""
    job_url: str = ""
    source: str = ""
    industry_tags: list[str] = Field(default_factory=list)
    ecosystem_tags: list[str] = Field(default_factory=list)
    description: str = ""
    is_remote: bool = False
    work_type: str = ""
    # contract | contract_to_hire | temp | "" (job_finder.employment)
    employment_type: str = ""
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str = ""
    salary_period: str = ""
    salary_min_annualized: float | None = None
    salary_max_annualized: float | None = None
    # Provenance/confidence contract fields (mirrored by the frontend types):
    # salary_source: 'reported' | 'parsed_from_description' |
    # 'source_estimate' | None
    # date_confidence: 'exact' | 'fuzzy' | 'missing' | None
    # work_type_confidence: 'reported' | 'inferred' | None
    salary_source: str | None = None
    date_confidence: str | None = None
    work_type_confidence: str | None = None
    # Trust & freshness (ghost-job defense). date_posted is the job's TRUE
    # original post date (raw source string); the UI derives real age from it.
    # direct_from_company is True when the source links straight to the
    # employer's own ATS/board (Greenhouse, Lever, Ashby, Workable, ...).
    date_posted: str | None = None
    # When the source last said it edited the posting (Greenhouse updated_at).
    date_updated: str | None = None
    direct_from_company: bool = False


class MatchReason(BaseModel):
    code: str
    label: str


class AgentFit(BaseModel):
    """The connected assistant's fit verdict for one work row."""

    rank: int | None = None
    verdict: Literal["strong", "good", "reach", "skip"]
    why: str = ""
    caveat: str = ""


class LocalFit(BaseModel):
    """A fast offline skill-coverage signal (keyword overlap), shown instantly
    so every row has a hint before the agent's deeper verdict. Not a fit score."""

    band: Literal["close", "partial", "weak"]
    skill_count: int = 0
    matched_skills: list[str] = Field(default_factory=list)


class ApplicationResponse(ApplicationBase):
    id: int
    # Quest verticals. vertical matches packages/ui/src/tokens.ts
    # (career|camera|study|lens|party); every field defaults to the career
    # shape so existing consumers deserialize unchanged.
    vertical: str = "career"
    event_start: datetime | None = None
    event_end: datetime | None = None
    is_rolling: bool = False
    first_quest_ok: bool = False
    quest_json: str = ""
    # quest_json parsed for card rendering; None when absent or unparseable.
    quest: dict | None = None
    overall_score: float | None = None
    technical_score: float | None = None
    leadership_score: float | None = None
    platform_building_score: float | None = None
    comp_potential_score: float | None = None
    company_trajectory_score: float | None = None
    culture_fit_score: float | None = None
    career_progression_score: float | None = None
    recommendation: str = ""
    # Which scale scored the row: 'ai' (LLM) | 'keyword' (offline fallback,
    # lenient thresholds) | None (unscored). Mirrored by the frontend types.
    score_source: str | None = None
    rank_source: Literal["hybrid", "lexical"] | None = None
    match_bucket: Literal["primary", "adjacent"] | None = None
    # The connected assistant's own fit verdict for this row from the last
    # headless run (set_work_fit). None until a run judges it.
    agent_fit: AgentFit | None = None
    # Fast offline skill-coverage hint, present on the browse board immediately.
    local_fit: LocalFit | None = None
    match_reasons: list[MatchReason] = Field(default_factory=list)
    score_reasoning: str = ""
    key_strengths: list[str] = []
    key_gaps: list[str] = []
    # Per-dimension keyword evidence:
    # {<dimension>: {"matched": [...], "missing_top": [...]}}
    score_evidence: dict[str, dict] | None = None
    funding_stage: str | None = None
    total_funding: str | None = None
    employee_count: str | None = None
    company_type: str = ""
    company_intel_json: str = ""
    resume_tweaks_json: str = ""
    evaluation_report_json: str = ""
    cover_letter: str = ""
    application_method: str = ""
    profile: str = "default"
    status: str = "found"
    date_found: datetime | None = None
    date_applied: datetime | None = None
    notes: str = ""
    contact_name: str = ""
    contact_email: str = ""
    referral_source: str = ""
    url_status: str = "unknown"
    last_checked_at: datetime | None = None
    # Why the board kept this row: posted | updated | listed | verified_open.
    # Anything but "posted" means older, still open. None on an unknown date.
    freshness_basis: str | None = None
    # "$200k near top of range" when the saved floor sits above the stated
    # range's midpoint (job_finder.pay_floor). Set by the Find Work board only.
    pay_note: str = ""
    user_feedback: str = ""
    feedback_notes: str = ""
    # Tags the run that last surfaced this job (overwritten on each rediscovery).
    search_run_id: str | None = None
    # Tags the run that originally found this job (set once, never overwritten).
    # The UI uses this to mark truly-new jobs in the latest run vs jobs that
    # earlier runs already surfaced.
    first_seen_run_id: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class ApplicationListResponse(BaseModel):
    items: list[ApplicationResponse]
    total: int
    page: int = 1
    page_size: int = 25


class ProfileWorkListResponse(ApplicationListResponse):
    profile_configured: bool = False
    resume_available: bool = False
    jurisdiction_configured: bool = False
    candidate_queries: list[str] = Field(default_factory=list)
    filters_applied: dict = Field(default_factory=dict)
    ranking_owner: str = "connected_agent"
    # Coverage is computed across the filtered lane before pagination and only
    # counts judgments whose posting/profile fingerprints are still current.
    reviewed_count: int = 0
    ranked_count: int = 0
    skipped_count: int = 0
    unreviewed_count: int = 0
    # source kind -> count across the full in-lane set, for the browse chips.
    source_categories: dict[str, int] = Field(default_factory=dict)
    # leadership level -> count across the full in-lane set, for the level chips.
    levels: dict[str, int] = Field(default_factory=dict)
    retrieval_note: str = ""


class ApplicationUpdate(BaseModel):
    status: str | None = None
    notes: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    referral_source: str | None = None
    # The log writes user-entered quest facts here, e.g. {"paid_out": 45}
    # when a quest is marked done with a real paid figure. Must be a JSON
    # object; the value is stored verbatim and never inferred server-side.
    quest_json: str | None = None

    @field_validator("quest_json")
    @classmethod
    def _quest_json_is_object(cls, v: str | None) -> str | None:
        if v is None:
            return v
        import json

        try:
            parsed = json.loads(v)
        except json.JSONDecodeError as exc:
            raise ValueError("quest_json must be valid JSON") from exc
        if not isinstance(parsed, dict):
            raise ValueError("quest_json must be a JSON object")
        return v


class StatusUpdate(BaseModel):
    # One shared lifecycle, widened additively for quests. 'clipped' is the
    # real saved/shortlisted status (the board used to overload 'reviewed',
    # which stays valid); booked/attended/paid_out/expired cover the quest
    # lifecycle; 'shelved' is the log's put-aside state (reopen restores it).
    # Every pre-existing value stays valid.
    status: Literal[
        "found", "reviewed", "clipped", "applying", "applied", "interviewing",
        "offer", "rejected", "withdrawn", "shelved",
        "booked", "attended", "paid_out", "expired",
    ]
    notes: str | None = None


class FeedbackUpdate(BaseModel):
    """Quick thumbs up/down signal from job cards."""

    feedback: Literal["up", "down", ""]
    notes: str | None = None


class ApplicationCreate(BaseModel):
    job_title: str
    company: str = ""
    location: str = ""
    job_url: str = ""
    source: str = "manual"
    description: str = ""
    is_remote: bool = False
    salary_min: float | None = None
    salary_max: float | None = None
    status: str = "found"
    notes: str = ""
    profile: str = "default"
    # Which lane the row belongs to. The log's composer writes 'personal'
    # (source 'user', no URL); everything else defaults to career. Validated
    # against APPLICATION_VERTICALS on save.
    vertical: str = "career"
