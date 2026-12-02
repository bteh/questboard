"""SQLite application tracking database using SQLAlchemy."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Callable, Iterable, Optional

logger = logging.getLogger(__name__)

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    create_engine,
    text as _sql_text,
)
from sqlalchemy.orm import DeclarativeBase, Query, Session, scoped_session, sessionmaker

# Vertical vocabulary stored on applications rows. Must stay identical to the
# The storable vertical vocabulary derives from the kinds registry
# (packages/kinds/kinds.json): every kind id plus every legacy vertical
# spelling, so old rows and new kind-id rows are both valid. 'personal' is
# the log's own lane: quests the user writes themselves. It is storable and
# readable here, but the quest scrapers never produce it (/quests/refresh
# validates against job_finder.quests.QUEST_VERTICALS, which excludes it)
# and every career surface stays scoped away from it by
# scoped_applications' career default.
from job_finder.kinds import known_vertical_values as _known_vertical_values

APPLICATION_VERTICALS = tuple(sorted(_known_vertical_values() | {"personal"}))


def _utcnow() -> datetime:
    """Return current UTC datetime (timezone-aware)."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class ApplicationRecord(Base):
    """Tracks every job application through the pipeline."""

    __tablename__ = "applications"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Job info
    job_title = Column(String(500), nullable=False)
    company = Column(String(300), nullable=False)
    location = Column(String(300), default="")
    # The US states this location names, comma-wrapped (",AL,CT,VA," or
    # ""), parsed at save time (job_finder.us_states). The place filter
    # matches a typed state against this instead of guessing from prose;
    # see us_states for why parse-at-ingest beats query-time tokenizing.
    state_codes = Column(String(200), default="", index=True)
    # The stated remote scope ('us'/'worldwide'/'intl'/''), parsed at ingest
    # from the location text: a US place filter must not pass a job that is
    # remote only for another country. See remote_scope.classify_remote_scope.
    remote_scope = Column(String(12), default="", index=True)
    # The stated employment type ('contract'/'contract_to_hire'/'temp'/''),
    # classified at save time from the title, description, and the board's
    # own job type. See job_finder.employment.
    employment_type = Column(String(20), default="", server_default="", index=True)
    # Uniqueness is per POOL, not global (see __table_args__): the hosted
    # shared board keeps one row per URL in the NULL-workspace pool, and a
    # workspace's clone-on-touch copy of a shared quest row may carry the
    # same URL as the original.
    job_url = Column(String(2000), nullable=True)
    source = Column(String(100), default="")  # LinkedIn, Indeed, etc.
    # Source-independent taxonomy. JSON arrays stored as text keep SQLite
    # local-first while allowing one posting/company to belong to multiple
    # industries or ecosystems. Source remains provenance only.
    industry_tags = Column(Text, default="[]", server_default="[]")
    ecosystem_tags = Column(Text, default="[]", server_default="[]")
    description = Column(Text, default="")
    is_remote = Column(Boolean, default=False)
    work_type = Column(String(20), default="")  # remote, hybrid, onsite

    # Salary info
    salary_min = Column(Float, nullable=True)
    salary_max = Column(Float, nullable=True)
    salary_currency = Column(String(16), default="")
    salary_period = Column(String(20), default="")
    salary_min_annualized = Column(Float, nullable=True)
    salary_max_annualized = Column(Float, nullable=True)
    # Provenance: 'reported' | 'parsed_from_description' | NULL (unknown)
    salary_source = Column(String(40), nullable=True)
    estimated_total_comp = Column(String(200), default="")

    # Scoring
    overall_score = Column(Float, nullable=True)
    technical_score = Column(Float, nullable=True)
    leadership_score = Column(Float, nullable=True)
    platform_building_score = Column(Float, nullable=True)
    comp_potential_score = Column(Float, nullable=True)
    company_trajectory_score = Column(Float, nullable=True)
    culture_fit_score = Column(Float, nullable=True)
    career_progression_score = Column(Float, nullable=True)
    recommendation = Column(String(50), default="")  # STRONG_APPLY, APPLY, MAYBE, SKIP
    # Provenance: 'ai' (LLM scored the job) | 'keyword' (TF-IDF/keyword scorer,
    # which uses lenient thresholds) | NULL (unscored). The two scales share the
    # recommendation labels, so the UI needs to know which one wrote the row.
    score_source = Column(String(40), nullable=True)
    # Retrieval order is intentionally separate from the legacy 0-100 fit
    # score. The raw value is internal; clients receive only provenance,
    # bucket, and deterministic reasons.
    rank_score = Column(Float, nullable=True)
    rank_source = Column(String(20), nullable=True)  # hybrid | lexical
    match_bucket = Column(String(20), nullable=True)  # primary | adjacent
    match_reasons_json = Column(Text, default="")
    # The connected assistant's own fit verdict from the last headless run,
    # keyed to this row. JSON: {rank:int, verdict:"strong|good|reach|skip",
    # why:str, caveat:str, run_id:str, at:iso}. Empty until a run writes it.
    agent_fit_json = Column(Text, default="")
    score_reasoning = Column(Text, default="")
    key_strengths = Column(Text, default="")  # JSON array
    key_gaps = Column(Text, default="")  # JSON array
    # JSON object: {<dimension>: {"matched": [...], "missing_top": [...]}}
    score_evidence_json = Column(Text, default="")

    # Company intel
    funding_stage = Column(String(100), nullable=True)
    total_funding = Column(String(100), nullable=True)
    employee_count = Column(String(100), nullable=True)
    company_intel_json = Column(Text, default="")  # Full CompanyIntel as JSON
    company_type = Column(String(50), default="Unknown")  # FAANG+, Big Tech, etc.

    # Application materials
    resume_tweaks_json = Column(Text, default="")  # ResumeOptimization as JSON
    cover_letter = Column(Text, default="")
    evaluation_report_json = Column(Text, default="")  # EvaluationReport as JSON — per-JD requirement mapping, archetype, framing, red flags

    # Application method and profile
    application_method = Column(String(100), default="")  # manual, greenhouse, lever
    profile = Column(String(100), default="default")  # which profile found this job
    # search_run_id is updated to the most recent run that re-surfaced this job.
    # first_seen_run_id is set ONCE on initial insert and never overwritten — it
    # answers "which run originally found this job?" Used by the UI to mark
    # truly-new jobs in the latest run vs re-discoveries.
    search_run_id = Column(String(12), nullable=True)
    first_seen_run_id = Column(String(12), nullable=True, index=True)
    workspace_id = Column(String(64), nullable=True, index=True)

    # Quest vertical: which board lane this row belongs to (career, camera,
    # study, lens, party). Career machinery must read rows through
    # scoped_applications() so quest rows stay invisible unless a caller opts in.
    vertical = Column(String(20), nullable=False, default="career", server_default="career")
    # Dated quests (tapings, study sessions, gigs). NULL for ordinary jobs.
    event_start = Column(DateTime, nullable=True)
    event_end = Column(DateTime, nullable=True)
    # Standing sign-up platforms (UserTesting-style), undated by design.
    is_rolling = Column(Boolean, default=False, server_default=_sql_text("0"))
    first_quest_ok = Column(Boolean, default=False, server_default=_sql_text("0"))
    # Quest-only detail (screeners, headcount, session length, party stake).
    quest_json = Column(Text, default="", server_default="")

    # Status tracking
    status = Column(String(50), default="found")
    date_found = Column(DateTime, default=_utcnow)
    date_applied = Column(DateTime, nullable=True)
    date_response = Column(DateTime, nullable=True)

    # Notes
    notes = Column(Text, default="")
    contact_name = Column(String(300), default="")
    contact_email = Column(String(300), default="")
    referral_source = Column(String(300), default="")

    # User feedback — quick thumbs signal collected from job cards. Drives
    # future per-user weight tuning; for now, just stored.
    user_feedback = Column(String(8), default="")  # "up" | "down" | ""
    feedback_notes = Column(Text, default="")

    # URL liveness. "expired" is the absence tombstone: the source's own
    # feed stopped listing this row (or it aged past the source's staleness
    # window), so it leaves the board without losing the record. A re-listed
    # URL revives to "unknown" on the next save.
    url_status = Column(String(20), default="unknown")  # alive, dead, unknown, expired
    last_checked_at = Column(DateTime, nullable=True)
    # when the row's own source last CONFIRMED it (fed by every re-scrape);
    # expiry in job_finder.expiry reads this, never date_found
    last_seen_at = Column(DateTime, nullable=True, index=True)

    # Posting date provenance — the job's TRUE original post date as reported by
    # the source board, kept distinct from date_found (when WE first saw it) so
    # the UI can show real age and flag stale/ghost reposts. Stored as the raw
    # source string (ISO or YYYY-MM-DD); the frontend parses it at display time.
    date_posted = Column(String(40), default="")
    date_confidence = Column(String(20), default="")  # exact | fuzzy | missing
    # When the source last said it edited the posting (Greenhouse updated_at),
    # same stored shape as date_posted; the board's freshness gate reads it.
    date_updated = Column(String(40), default="")

    # Timestamps
    created_at = Column(DateTime, default=_utcnow)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        Index("ix_applications_vertical", "vertical"),
        Index("ix_applications_vertical_status", "vertical", "status"),
        Index("ix_applications_event_start", "event_start"),
        Index(
            "ix_applications_workspace_rank",
            "workspace_id",
            "vertical",
            "match_bucket",
            "rank_score",
        ),
        # one row per URL inside a workspace (NULLs compare distinct, so
        # the shared pool needs its own partial index below)
        Index("uq_applications_url_workspace", "job_url", "workspace_id", unique=True),
        # one row per URL in the shared/local pool
        Index(
            "uq_applications_shared_url",
            "job_url",
            unique=True,
            sqlite_where=_sql_text("workspace_id IS NULL"),
            postgresql_where=_sql_text("workspace_id IS NULL"),
        ),
    )

    def __repr__(self) -> str:
        return f"<Application {self.company} - {self.job_title} ({self.status})>"

    @property
    def strengths_list(self) -> list[str]:
        if self.key_strengths:
            try:
                return json.loads(self.key_strengths)
            except json.JSONDecodeError:
                return []
        return []

    @property
    def gaps_list(self) -> list[str]:
        if self.key_gaps:
            try:
                return json.loads(self.key_gaps)
            except json.JSONDecodeError:
                return []
        return []

    @property
    def score_evidence(self) -> dict | None:
        if self.score_evidence_json:
            try:
                data = json.loads(self.score_evidence_json)
            except json.JSONDecodeError:
                return None
            return data if isinstance(data, dict) else None
        return None


class ScrapeRunRecord(Base):
    """One row per source per fetch: the run log the trust layer reads.

    A source that silently breaks (site redesign, soft block, schema drift)
    looks identical to a quiet day unless every fetch is recorded. Triage is
    one query against this table; health verdicts live in
    job_finder.source_health.
    """

    __tablename__ = "scrape_runs"

    id = Column(Integer, primary_key=True, index=True)
    source = Column(String(64), nullable=False, index=True)
    vertical = Column(String(32), default="career")
    started_at = Column(DateTime, default=_utcnow, index=True)
    duration_s = Column(Float, default=0.0)
    # ok (rows came back) | zero_rows | exception | timeout
    finish_reason = Column(String(32), default="ok")
    rows_found = Column(Integer, default=0)
    # rows the row contract rejected before anything landed
    # (job_finder.row_contract); a spike here means selector drift or an
    # over-tight contract, both worth a human look
    rows_invalid = Column(Integer, default=0)
    # first line of the failure, truncated; empty when the run finished
    error_sample = Column(Text, default="")

    def __repr__(self) -> str:
        return f"<ScrapeRun {self.source} {self.finish_reason} rows={self.rows_found}>"


class JobEmbedding(Base):
    """A dense vector for one application row, for semantic resume matching.

    Ships dark: rows are written only by the batch indexer
    (job_finder.embeddings_index) when the optional embedding model is
    installed, and nothing reads them until the hybrid ranker turns on. One
    row per application; ``content_hash`` gates re-embedding so an unchanged
    re-scrape re-embeds nothing. The vector is raw little-endian float32
    bytes, L2-normalized at encode time so cosine similarity is a dot product.
    """

    __tablename__ = "job_embeddings"

    application_id = Column(
        Integer,
        ForeignKey("applications.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # which model produced the vector, so a model swap re-embeds cleanly
    model = Column(String(64), nullable=False)
    dim = Column(Integer, nullable=False)
    # sha256 of (model + embedded text); unchanged hash => skip re-embedding
    content_hash = Column(String(64), nullable=False)
    vector = Column(LargeBinary, nullable=False)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)


def record_scrape_runs(runs: list[dict]) -> None:
    """Persist run-log rows; never raises (a broken log must not kill a scrape)."""
    if not runs:
        return
    try:
        session = get_session()
    except Exception:
        logger.warning("scrape run log: no database session, dropping %d rows", len(runs))
        return
    try:
        for run in runs:
            session.add(
                ScrapeRunRecord(
                    source=str(run.get("source", ""))[:64],
                    vertical=str(run.get("vertical", "career"))[:32],
                    started_at=run.get("started_at") or _utcnow(),
                    duration_s=float(run.get("duration_s") or 0.0),
                    finish_reason=str(run.get("finish_reason", "ok"))[:32],
                    rows_found=int(run.get("rows_found") or 0),
                    rows_invalid=int(run.get("rows_invalid") or 0),
                    error_sample=str(run.get("error_sample", ""))[:500],
                )
            )
        session.commit()
    except Exception:
        logger.warning("scrape run log: failed to persist rows", exc_info=True)
        session.rollback()
    finally:
        session.close()


def latest_scrape_attempts() -> dict[str, datetime]:
    """Newest run started_at per source, any outcome. Empty on any failure.

    The scheduler measures cadence from the last attempt, so a failing
    source retries at its declared rhythm instead of every tick.
    """
    try:
        session = get_session()
    except Exception:
        return {}
    try:
        from sqlalchemy import func

        rows = (
            session.query(ScrapeRunRecord.source, func.max(ScrapeRunRecord.started_at))
            .group_by(ScrapeRunRecord.source)
            .all()
        )
        return {source: started for source, started in rows if started is not None}
    except Exception:
        logger.warning("scrape run log: attempts read failed", exc_info=True)
        return {}
    finally:
        session.close()


def get_recent_scrape_runs(
    days: int = 14,
    source: str | None = None,
    limit: int | None = None,
) -> list[ScrapeRunRecord]:
    """Run-log rows from the last N days, newest first. Empty on any failure."""
    try:
        session = get_session()
    except Exception:
        return []
    try:
        from datetime import timedelta

        cutoff = _utcnow() - timedelta(days=days)
        query = (
            session.query(ScrapeRunRecord)
            .filter(ScrapeRunRecord.started_at >= cutoff)
            .order_by(ScrapeRunRecord.started_at.desc())
        )
        if source:
            query = query.filter(ScrapeRunRecord.source == source)
        if limit is not None:
            query = query.limit(limit)
        return query.all()
    except Exception:
        logger.warning("scrape run log: read failed", exc_info=True)
        return []
    finally:
        session.close()


def scoped_applications(
    query_or_session,
    verticals: list[str] | tuple[str, ...] | None = None,
) -> Query:
    """Mandatory vertical scope for ApplicationRecord queries.

    Defaults to career, so legacy consumers (listings, analytics, exports,
    purges, backfills) can never see or touch quest rows without opting in
    explicitly. Accepts a Session (starts a fresh query) or an existing query
    (adds the filter). Raises ValueError on a vertical outside the vocabulary.
    """
    if isinstance(query_or_session, Query):
        query = query_or_session
    else:
        query = query_or_session.query(ApplicationRecord)
    wanted = tuple(verticals) if verticals else ("career",)
    unknown = [v for v in wanted if v not in APPLICATION_VERTICALS]
    if unknown:
        raise ValueError(f"unknown application vertical(s): {unknown}")
    if len(wanted) == 1:
        return query.filter(ApplicationRecord.vertical == wanted[0])
    return query.filter(ApplicationRecord.vertical.in_(wanted))


# Database connection management

_engine = None
_SessionLocal = None

DB_PATH = os.path.join(
    os.getenv("JOB_FINDER_DATA_DIR", os.path.join(os.getcwd(), "data")),
    "job_tracker.db",
)


def _resolved_database_url(db_path: str | None = None) -> str:
    if db_path and "://" in db_path:
        return db_path
    if db_path:
        return f"sqlite:///{db_path}"
    env_url = os.getenv("JOB_FINDER_DATABASE_URL") or os.getenv("DATABASE_URL")
    if env_url:
        return env_url
    return f"sqlite:///{DB_PATH}"


def _should_manage_schema(database_url: str) -> bool:
    env_value = os.getenv("JOB_FINDER_MANAGE_SCHEMA", "").strip().lower()
    if env_value in {"1", "true", "yes", "on"}:
        return True
    if env_value in {"0", "false", "no", "off"}:
        return False
    return database_url.startswith("sqlite:///")


def _migrate_db(engine) -> None:
    """Add any missing columns to existing tables (lightweight migration)."""
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    if "applications" not in inspector.get_table_names():
        return

    existing_cols = {c["name"] for c in inspector.get_columns("applications")}
    with engine.begin() as conn:
        if "profile" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN profile VARCHAR(100) DEFAULT 'default'")
            )
        if "company_type" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN company_type VARCHAR(50) DEFAULT 'Unknown'")
            )
        if "work_type" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN work_type VARCHAR(20) DEFAULT ''")
            )
        if "industry_tags" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN industry_tags TEXT DEFAULT '[]'")
            )
        if "ecosystem_tags" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN ecosystem_tags TEXT DEFAULT '[]'")
            )
        if "url_status" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN url_status VARCHAR(20) DEFAULT 'unknown'")
            )
        if "last_seen_at" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN last_seen_at DATETIME")
            )
            # existing rows were last confirmed when they were found; NULL
            # would exempt them from expiry forever. Guard the source column:
            # a minimal legacy table may predate date_found entirely.
            if "date_found" in existing_cols:
                conn.execute(
                    text("UPDATE applications SET last_seen_at = date_found WHERE last_seen_at IS NULL")
                )
        if "last_checked_at" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN last_checked_at DATETIME")
            )
        if "state_codes" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN state_codes VARCHAR(200) DEFAULT ''")
            )
        # Backfill parsed states every startup for rows that still lack them
        # (predate the column, or a DB that got the column without the
        # backfill during an intermediate deploy). Idempotent: only rows with
        # a location and no codes are read, and only a non-empty parse writes,
        # so after the first pass this matches nothing and costs one SELECT.
        # Guarded on location: a minimal legacy table may lack it.
        if "location" in existing_cols:
            from job_finder.us_states import state_codes_field

            rows = conn.execute(
                text(
                    "SELECT id, location FROM applications "
                    "WHERE location IS NOT NULL AND location != '' "
                    "AND (state_codes IS NULL OR state_codes = '')"
                )
            ).fetchall()
            for _id, _loc in rows:
                codes = state_codes_field(_loc)
                if codes:
                    conn.execute(
                        text("UPDATE applications SET state_codes = :c WHERE id = :i"),
                        {"c": codes, "i": _id},
                    )
        if "remote_scope" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN remote_scope VARCHAR(12) DEFAULT ''")
            )
        # Backfill remote scope the same idempotent way as state_codes: only
        # rows with a location and no scope are read, only a non-empty
        # classification writes.
        if "location" in existing_cols:
            from job_finder.remote_scope import classify_remote_scope

            rows = conn.execute(
                text(
                    "SELECT id, location FROM applications "
                    "WHERE location IS NOT NULL AND location != '' "
                    "AND (remote_scope IS NULL OR remote_scope = '')"
                )
            ).fetchall()
            for _id, _loc in rows:
                scope = classify_remote_scope(_loc)
                if scope:
                    conn.execute(
                        text("UPDATE applications SET remote_scope = :s WHERE id = :i"),
                        {"s": scope, "i": _id},
                    )
        if "employment_type" not in existing_cols:
            # Backfilled once by models/employment_type_repair at startup.
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN employment_type VARCHAR(20) DEFAULT ''")
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_applications_employment_type "
                    "ON applications (employment_type)"
                )
            )
        if "date_posted" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN date_posted VARCHAR(40) DEFAULT ''")
            )
        if "date_confidence" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN date_confidence VARCHAR(20) DEFAULT ''")
            )
        if "date_updated" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN date_updated VARCHAR(40) DEFAULT ''")
            )
        if "search_run_id" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN search_run_id VARCHAR(12)")
            )
        if "first_seen_run_id" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN first_seen_run_id VARCHAR(12)")
            )
        # Backfill on every startup — rows that already had a search_run_id keep
        # it as the original-discovery run. The UPDATE only touches NULL values
        # so it's idempotent and cheap on subsequent boots. Rows without any
        # run_id stay null — they pre-date run tracking and can't be
        # retroactively assigned.
        conn.execute(
            text(
                "UPDATE applications SET first_seen_run_id = search_run_id "
                "WHERE first_seen_run_id IS NULL AND search_run_id IS NOT NULL"
            )
        )
        if "workspace_id" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN workspace_id VARCHAR(64)")
            )
        if "salary_currency" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN salary_currency VARCHAR(16) DEFAULT ''")
            )
        if "salary_period" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN salary_period VARCHAR(20) DEFAULT ''")
            )
        if "salary_min_annualized" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN salary_min_annualized FLOAT")
            )
        if "salary_max_annualized" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN salary_max_annualized FLOAT")
            )
        if "salary_source" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN salary_source VARCHAR(40)")
            )
        if "score_source" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN score_source VARCHAR(40)")
            )
        if "rank_score" not in existing_cols:
            conn.execute(text("ALTER TABLE applications ADD COLUMN rank_score FLOAT"))
        if "rank_source" not in existing_cols:
            conn.execute(text("ALTER TABLE applications ADD COLUMN rank_source VARCHAR(20)"))
        if "match_bucket" not in existing_cols:
            conn.execute(text("ALTER TABLE applications ADD COLUMN match_bucket VARCHAR(20)"))
        if "match_reasons_json" not in existing_cols:
            conn.execute(text("ALTER TABLE applications ADD COLUMN match_reasons_json TEXT DEFAULT ''"))
        if "agent_fit_json" not in existing_cols:
            conn.execute(text("ALTER TABLE applications ADD COLUMN agent_fit_json TEXT DEFAULT ''"))
        # Backfill score provenance, idempotent: only scored rows with no
        # source are touched. The stored reasoning format tells the scales
        # apart: the keyword/baseline scorer writes "Scoring (...)" reasoning,
        # the LLM writes prose, and a score with empty reasoning also came
        # from the keyword scorer.
        if "overall_score" in existing_cols and "score_reasoning" in existing_cols:
            conn.execute(
                text(
                    "UPDATE applications SET score_source = CASE "
                    "WHEN score_reasoning LIKE 'Scoring (%' THEN 'keyword' "
                    "WHEN score_reasoning IS NOT NULL AND score_reasoning != '' THEN 'ai' "
                    "ELSE 'keyword' END "
                    "WHERE overall_score IS NOT NULL "
                    "AND (score_source IS NULL OR score_source = '')"
                )
            )
        if "evaluation_report_json" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN evaluation_report_json TEXT DEFAULT ''")
            )
        if "user_feedback" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN user_feedback VARCHAR(8) DEFAULT ''")
            )
        if "feedback_notes" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN feedback_notes TEXT DEFAULT ''")
            )
        if "score_evidence_json" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN score_evidence_json TEXT DEFAULT ''")
            )
        if "vertical" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN vertical VARCHAR(20) NOT NULL DEFAULT 'career'")
            )
        if "event_start" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN event_start DATETIME")
            )
        if "event_end" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN event_end DATETIME")
            )
        if "is_rolling" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN is_rolling BOOLEAN DEFAULT 0")
            )
        if "first_quest_ok" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN first_quest_ok BOOLEAN DEFAULT 0")
            )
        if "quest_json" not in existing_cols:
            conn.execute(
                text("ALTER TABLE applications ADD COLUMN quest_json TEXT DEFAULT ''")
            )
        # Taxonomy backfill. '[]' is a classified answer (nothing found);
        # only NULL means never classified. Rule changes belong to the
        # versioned company_taxonomy repair in maintenance.py, not here.
        from job_finder.company_taxonomy import classify_job_taxonomy, tags_json

        # A few very old/minimal local DBs predate even source/description.
        # Select empty aliases for absent legacy columns so this additive
        # migration never blocks the later create_all/schema-drift repairs.
        def _taxonomy_select(name: str) -> str:
            if name in existing_cols or name in {"industry_tags", "ecosystem_tags"}:
                return name
            return f"'' AS {name}"

        taxonomy_fields = ", ".join(_taxonomy_select(name) for name in (
            "id", "company", "source", "job_title", "description",
            "industry_tags", "ecosystem_tags",
        ))
        # ADD COLUMN gives legacy rows '[]' without classifying them, so the
        # boot that adds the columns sweeps '' and '[]' once.
        taxonomy_where = (
            "WHERE industry_tags IS NULL OR industry_tags IN ('', '[]') "
            "OR ecosystem_tags IS NULL OR ecosystem_tags = ''"
            if not {"industry_tags", "ecosystem_tags"} <= existing_cols
            else "WHERE industry_tags IS NULL OR ecosystem_tags IS NULL"
        )
        taxonomy_rows = conn.execute(
            text(f"SELECT {taxonomy_fields} FROM applications {taxonomy_where}")
        ).fetchall()
        for row in taxonomy_rows:
            industries, ecosystems = classify_job_taxonomy(
                company=row.company,
                source=row.source,
                title=row.job_title,
                description=row.description,
                industry_tags=row.industry_tags,
                ecosystem_tags=row.ecosystem_tags,
            )
            conn.execute(
                text(
                    "UPDATE applications SET industry_tags = :industries, "
                    "ecosystem_tags = :ecosystems WHERE id = :id"
                ),
                {
                    "industries": tags_json(industries),
                    "ecosystems": tags_json(ecosystems),
                    "id": row.id,
                },
            )
        # create_all skips tables that already exist, so existing DBs need the
        # quest indexes created here. The composite index needs status, which
        # every real DB has; skip it on partial tables instead of failing boot.
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_applications_vertical ON applications (vertical)"
        ))
        if "status" in existing_cols:
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_applications_vertical_status ON applications (vertical, status)"
            ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_applications_workspace_rank "
            "ON applications (workspace_id, vertical, match_bucket, rank_score)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_applications_event_start ON applications (event_start)"
        ))
        # Convert empty job_url strings to NULL (allows multiple NULLs in unique column)
        conn.execute(text("UPDATE applications SET job_url = NULL WHERE job_url = ''"))

    # the run log grows columns too (created via create_all on fresh DBs,
    # added here for existing local DBs; hosted uses alembic)
    if "scrape_runs" in inspector.get_table_names():
        run_cols = {c["name"] for c in inspector.get_columns("scrape_runs")}
        if "rows_invalid" not in run_cols:
            with engine.begin() as conn:
                conn.execute(
                    text("ALTER TABLE scrape_runs ADD COLUMN rows_invalid INTEGER DEFAULT 0")
                )

    # One-time, versioned DATA repairs (vs the schema migrations above).
    # Runs here so every startup path that migrates a local SQLite DB, the
    # src pipeline, the dev backend, and the desktop sidecar (both delegate
    # to this function), repairs old rows automatically. Each repair is
    # marker-gated in the data_repairs table, so this costs one SELECT per
    # launch once applied. Never raises.
    from job_finder.models.maintenance import run_startup_repairs

    run_startup_repairs(engine)


def init_db(db_path: str | None = None) -> None:
    """Initialize the database and create tables."""
    global _engine, _SessionLocal

    database_url = _resolved_database_url(db_path)
    using_sqlite = database_url.startswith("sqlite:///")
    if using_sqlite:
        path = database_url.removeprefix("sqlite:///")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        engine_kwargs = {
            "echo": False,
            "connect_args": {"check_same_thread": False},
        }
    else:
        engine_kwargs = {
            "echo": False,
            "pool_pre_ping": True,
        }

    _engine = create_engine(database_url, **engine_kwargs)
    if using_sqlite:
        # Enable WAL (Write-Ahead Logging) for crash safety + concurrent reads.
        # Survives power loss mid-write, allows readers and writers to proceed
        # in parallel — important for a desktop app where the user might close
        # their laptop lid mid-search. synchronous=NORMAL is the recommended
        # setting for WAL mode (FULL is overkill, OFF risks corruption).
        # See https://www.sqlite.org/wal.html
        with _engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA journal_mode = WAL")
            conn.exec_driver_sql("PRAGMA synchronous = NORMAL")
            conn.commit()
    if _should_manage_schema(database_url):
        if using_sqlite:
            _migrate_db(_engine)
        Base.metadata.create_all(_engine)
    _SessionLocal = scoped_session(sessionmaker(bind=_engine))


def get_session() -> Session:
    """Get a database session."""
    if _SessionLocal is None:
        init_db()
    return _SessionLocal()


def _close_session() -> None:
    """Properly close and remove the scoped session from the registry."""
    if _SessionLocal is not None:
        _SessionLocal.remove()


def _remote_scope_field(location: str | None, title: str | None = None) -> str:
    from job_finder.remote_scope import classify_remote_scope

    return classify_remote_scope(location, title=title)


def _newer_source_update(incoming: str | None, stored: str | None) -> bool:
    """True when the incoming source edit date is later than the stored one."""
    if not incoming:
        return False
    from job_finder.tools.scrapers._utils import _parse_posted_date

    new = _parse_posted_date(incoming)
    if new is None:
        return False
    old = _parse_posted_date(stored or "")
    return old is None or new > old


_PAY_FIELDS = (
    "salary_min", "salary_max", "salary_currency", "salary_period",
    "salary_min_annualized", "salary_max_annualized", "salary_source",
)


def _fill_missing_pay(record: ApplicationRecord, pay: dict[str, object]) -> bool:
    """Give a row that states no pay the incoming pay, every field together.

    A row with either bound keeps all of its pay fields: one listing's
    period, currency, annualized figure, or source must never pair with
    another listing's numbers. Returns True when the row was filled.
    """
    if record.salary_min or record.salary_max:
        return False
    if not (pay.get("salary_min") or pay.get("salary_max")):
        return False
    for field in _PAY_FIELDS:
        setattr(record, field, pay.get(field))
    return True


def known_job_urls(
    urls: Iterable[str],
    *,
    profile: str = "default",
    workspace_id: str | None = None,
) -> set[str]:
    """The subset of ``urls`` this pool already stores.

    Same scope as save_application's URL match, so a hit here means the save
    path will confirm that row (last_seen_at) instead of inserting.
    """
    wanted = sorted({url for url in urls if url})
    if not wanted:
        return set()
    session = get_session()
    try:
        query = session.query(ApplicationRecord.job_url)
        if workspace_id:
            query = query.filter(ApplicationRecord.workspace_id == workspace_id)
        else:
            query = query.filter(
                ApplicationRecord.workspace_id.is_(None),
                ApplicationRecord.profile == profile,
            )
        found: set[str] = set()
        for start in range(0, len(wanted), 500):
            chunk = wanted[start:start + 500]
            found.update(
                url for (url,) in query.filter(ApplicationRecord.job_url.in_(chunk)).all()
            )
        return found
    finally:
        _close_session()


def save_application(
    job_title: str,
    company: str,
    location: str = "",
    job_url: str = "",
    source: str = "",
    description: str = "",
    is_remote: bool = False,
    salary_min: float | None = None,
    salary_max: float | None = None,
    salary_currency: str = "",
    salary_period: str = "",
    salary_min_annualized: float | None = None,
    salary_max_annualized: float | None = None,
    overall_score: float | None = None,
    technical_score: float | None = None,
    leadership_score: float | None = None,
    platform_building_score: float | None = None,
    comp_potential_score: float | None = None,
    company_trajectory_score: float | None = None,
    culture_fit_score: float | None = None,
    career_progression_score: float | None = None,
    recommendation: str = "",
    score_reasoning: str = "",
    key_strengths: list[str] | str | None = None,
    key_gaps: list[str] | str | None = None,
    funding_stage: str | None = None,
    total_funding: str | None = None,
    employee_count: str | None = None,
    company_intel_json: str | None = None,
    cover_letter: str = "",
    resume_tweaks_json: str = "",
    evaluation_report_json: str = "",
    application_method: str = "",
    profile: str = "default",
    company_type: str = "Unknown",
    work_type: str = "",
    notes: str = "",
    search_run_id: str | None = None,
    workspace_id: str | None = None,
    *,
    score_evidence: dict | str | None = None,
    salary_source: str | None = None,
    score_source: str | None = None,
    rank_score: float | None = None,
    rank_source: str | None = None,
    match_bucket: str | None = None,
    match_reasons: list[dict] | str | None = None,
    industry_tags: list[str] | str | None = None,
    ecosystem_tags: list[str] | str | None = None,
    date_posted: str | None = None,
    date_confidence: str | None = None,
    date_updated: str | None = None,
    vertical: str = "career",
    event_start: datetime | None = None,
    event_end: datetime | None = None,
    is_rolling: bool = False,
    first_quest_ok: bool = False,
    quest_json: str = "",
    job_type: str | None = None,
    employment_type: str | None = None,
) -> ApplicationRecord | None:
    """Save a new application record to the database. Returns None if duplicate URL.

    ``job_type`` is the board's own label (JobSpy spelling); it feeds the
    employment classification and is not stored itself.
    """
    vertical = vertical or "career"
    if vertical not in APPLICATION_VERTICALS:
        raise ValueError(f"unknown application vertical: {vertical!r}")
    from job_finder.employment import employment_type_for_job

    employment_type = (
        employment_type_for_job({
            "title": job_title,
            "description": description,
            "job_type": job_type,
            "employment_type": employment_type,
        })
        if vertical == "career"
        else ""
    )
    # Store empty URLs as None so SQLite unique constraint allows multiples
    if not job_url:
        job_url = None

    # One stored shape, whatever the source gave: the board's "posted in the
    # last N days" filter compares this column as text.
    from job_finder.tools.scrapers._utils import normalize_posted_date

    date_posted = normalize_posted_date(date_posted)
    date_updated = normalize_posted_date(date_updated)

    if isinstance(score_evidence, dict):
        score_evidence_json = json.dumps(score_evidence)
    elif isinstance(score_evidence, str):
        score_evidence_json = score_evidence
    else:
        score_evidence_json = ""

    if isinstance(match_reasons, list):
        match_reasons_json = json.dumps(match_reasons)
    elif isinstance(match_reasons, str):
        match_reasons_json = match_reasons
    else:
        match_reasons_json = ""

    from job_finder.company_signals import industry_signals
    from job_finder.company_taxonomy import classify_job_taxonomy, parse_tags, tags_json

    resolved_industries, resolved_ecosystems = classify_job_taxonomy(
        company=company,
        source=source,
        title=job_title,
        description=description,
        industry_tags=[*parse_tags(industry_tags), *industry_signals(company, description)],
        ecosystem_tags=ecosystem_tags,
    )
    industry_tags_json = tags_json(resolved_industries)
    ecosystem_tags_json = tags_json(resolved_ecosystems)
    incoming_pay: dict[str, object] = {
        "salary_min": salary_min,
        "salary_max": salary_max,
        "salary_currency": salary_currency,
        "salary_period": salary_period,
        "salary_min_annualized": salary_min_annualized,
        "salary_max_annualized": salary_max_annualized,
        "salary_source": salary_source,
    }

    session = get_session()
    try:
        def _scope_query(query):
            if workspace_id:
                return query.filter(ApplicationRecord.workspace_id == workspace_id)
            return query.filter(ApplicationRecord.workspace_id.is_(None), ApplicationRecord.profile == profile)

        # Skip duplicates by URL — but stamp the current run_id
        if job_url:
            existing = _scope_query(
                session.query(ApplicationRecord).filter(ApplicationRecord.job_url == job_url)
            ).first()
            if existing:
                changed = False
                prior_updated_at = existing.updated_at
                # The source just re-listed this URL: confirm it, and revive
                # an absence tombstone (the offer came back; "unknown" lets
                # check_urls re-verify). Confirmation deliberately does NOT
                # bump updated_at: the log sorts by it, and a nightly
                # re-scrape must never reshuffle the user's log.
                existing.last_seen_at = _utcnow()
                if existing.url_status == "expired":
                    existing.url_status = "unknown"
                if search_run_id and existing.search_run_id != search_run_id:
                    existing.search_run_id = search_run_id
                    changed = True
                # A later source may state terms the first one hid (Indeed's
                # contract label). Silence never erases a stored type, and a
                # stated conversion path is never downgraded to plain contract.
                if employment_type and (
                    not existing.employment_type or employment_type == "contract_to_hire"
                ):
                    existing.employment_type = employment_type
                # Refresh classification on re-scrape so improved tagging (e.g.
                # source-based startup detection) replaces a stale value. Never
                # downgrade a known tier back to "Unknown".
                if (
                    company_type and company_type != "Unknown"
                    and existing.company_type != company_type
                ):
                    existing.company_type = company_type
                    changed = True
                if industry_tags_json != (getattr(existing, "industry_tags", "") or "[]"):
                    existing.industry_tags = industry_tags_json
                    changed = True
                # Funding read from a fuller description fills an empty field
                # without reshuffling the log; a stored value is never replaced.
                if funding_stage and not existing.funding_stage:
                    existing.funding_stage = funding_stage
                if total_funding and not existing.total_funding:
                    existing.total_funding = total_funding
                # Same rule for pay: a re-scrape that now reads the whole
                # posting fills a row saved without pay (SpaceX, Dec 2 2026).
                _fill_missing_pay(existing, incoming_pay)
                if ecosystem_tags_json != (getattr(existing, "ecosystem_tags", "") or "[]"):
                    existing.ecosystem_tags = ecosystem_tags_json
                    changed = True
                # Adopt a better post date on re-scrape: a listing that now
                # carries a verifiable date replaces an empty/guessed one, but a
                # known date is never downgraded back to a guess (rank order).
                _conf_rank = {"exact": 3, "fuzzy": 2, "missing": 1, "": 0}
                if date_posted and _conf_rank.get((date_confidence or "").lower(), 0) > _conf_rank.get(
                    (getattr(existing, "date_confidence", "") or "").lower(), 0
                ):
                    existing.date_posted = date_posted
                    existing.date_confidence = date_confidence or ""
                    changed = True
                # Source maintenance, like quest_json below: adopt the newest
                # edit date without reshuffling the log.
                if _newer_source_update(date_updated, getattr(existing, "date_updated", "")):
                    existing.date_updated = date_updated
                # A re-scrape can move a listing (or backfill a location the
                # first pass lacked); keep the parsed state codes in step.
                if location and location != (existing.location or ""):
                    from job_finder.us_states import state_codes_field

                    existing.location = location
                    existing.state_codes = state_codes_field(location)
                    existing.remote_scope = _remote_scope_field(location, existing.job_title)
                    changed = True
                elif not existing.state_codes and existing.location:
                    # backfill: rows saved before this column existed
                    from job_finder.us_states import state_codes_field

                    codes = state_codes_field(existing.location)
                    if codes:
                        existing.state_codes = codes
                        changed = True
                # A Side Quest's URL is its stable identity, not a frozen
                # snapshot. Sources can clarify requirements, deadlines, or
                # application steps after the first discovery. Refresh the
                # structured payload when it is present, while deliberately
                # leaving ``changed`` false: source maintenance must not bump
                # the user's log timestamp or make an old quest look new.
                # An empty later scrape never erases richer stored metadata.
                if (
                    vertical != "career"
                    and existing.vertical != "career"
                    and quest_json
                    and quest_json != (existing.quest_json or "")
                ):
                    existing.quest_json = quest_json
                if changed:
                    existing.updated_at = _utcnow()
                else:
                    # pin updated_at explicitly: the column's onupdate would
                    # otherwise fire because last_seen_at changed, and a
                    # nightly confirm must never reshuffle the log
                    from sqlalchemy.orm.attributes import flag_modified

                    existing.updated_at = prior_updated_at
                    flag_modified(existing, "updated_at")
                session.commit()
                session.refresh(existing)
                session.expunge(existing)
                return existing

        # Reconcile cross-source duplicates by normalized company + title.
        # Career only: two quests from the same org with the same title are
        # usually different sessions, and a quest must never merge into a job.
        #
        # Do not blindly keep the first URL.  A common discovery sequence is
        # BuiltIn/LinkedIn first, then the employer's Greenhouse/Ashby posting
        # on a later pull.  Keeping the aggregator row made a dead intermediary
        # link hide a live official application (YipitData #8080900 was the
        # production example).  Confirm that this is the same posting, then
        # promote the official URL/source in place so first-seen history and
        # any user workflow state stay attached to the same record.
        if vertical == "career" and job_title and company:
            from job_finder.pipeline import _normalize_company, _normalize_title
            from job_finder.dedup import same_posting
            from job_finder.job_trust import is_direct_source

            norm_co = _normalize_company(company)
            norm_title = _normalize_title(job_title)
            if norm_co and norm_title:
                # Narrow by case-insensitive company match first (SQL-level filter)
                from sqlalchemy import func
                co_words = norm_co.split()
                # Use the longest word in the company name for SQL LIKE filter
                longest_word = max(co_words, key=len) if co_words else norm_co
                candidates = (
                    scoped_applications(_scope_query(session.query(ApplicationRecord)))
                    .filter(
                        func.lower(ApplicationRecord.company).contains(longest_word),
                        ApplicationRecord.job_title.isnot(None),
                    )
                    .all()
                )
                for cand in candidates:
                    if (
                        _normalize_company(cand.company or "") == norm_co
                        and _normalize_title(cand.job_title or "") == norm_title
                    ):
                        incoming_job = {
                            "title": job_title,
                            "company": company,
                            "location": location,
                            "is_remote": bool(is_remote),
                            "url": job_url,
                            "source": source,
                            "description": description,
                        }
                        stored_job = {
                            "title": cand.job_title or "",
                            "company": cand.company or "",
                            "location": cand.location or "",
                            "is_remote": bool(cand.is_remote),
                            "url": cand.job_url or "",
                            "source": cand.source or "",
                            "description": cand.description or "",
                        }
                        # Same company/title is not enough: separate openings
                        # in Los Angeles and New York must remain separate.
                        if not same_posting(stored_job, incoming_job):
                            continue

                        # Update existing record if new data is richer
                        updated = False
                        existing_url_state = (cand.url_status or "").strip().lower()
                        promote_incoming_url = bool(job_url) and job_url != (cand.job_url or "") and (
                            (
                                is_direct_source(source)
                                and not is_direct_source(cand.source)
                            )
                            or existing_url_state in {"dead", "expired"}
                            or not cand.job_url
                        )
                        if promote_incoming_url:
                            cand.job_url = job_url
                            cand.source = source
                            # The incoming source just returned this posting;
                            # let the normal link verifier confirm the new URL.
                            cand.url_status = "unknown"
                            cand.last_checked_at = None
                            cand.last_seen_at = _utcnow()
                            if location:
                                from job_finder.us_states import state_codes_field

                                cand.location = location
                                cand.state_codes = state_codes_field(location)
                                cand.remote_scope = _remote_scope_field(location, cand.job_title)
                            cand.is_remote = bool(is_remote)
                            if work_type:
                                cand.work_type = work_type
                            updated = True
                        else:
                            # Seeing the same opening from another current
                            # source still confirms that it has not vanished.
                            cand.last_seen_at = _utcnow()
                        if _fill_missing_pay(cand, incoming_pay):
                            updated = True
                        if employment_type and not cand.employment_type:
                            cand.employment_type = employment_type
                            updated = True
                        if date_posted:
                            from job_finder.tools.scrapers._utils import _parse_posted_date

                            confidence_rank = {"exact": 3, "fuzzy": 2, "missing": 1, "": 0}
                            incoming_conf = (date_confidence or "").strip().lower()
                            stored_conf = (getattr(cand, "date_confidence", "") or "").strip().lower()
                            replace_date = confidence_rank.get(incoming_conf, 0) > confidence_rank.get(
                                stored_conf, 0
                            )
                            if confidence_rank.get(incoming_conf, 0) >= 2 and confidence_rank.get(
                                stored_conf, 0
                            ) >= 2:
                                incoming_date = _parse_posted_date(date_posted)
                                stored_date = _parse_posted_date(getattr(cand, "date_posted", ""))
                                replace_date = bool(
                                    incoming_date is not None
                                    and (stored_date is None or incoming_date > stored_date)
                                )
                            if replace_date:
                                cand.date_posted = date_posted
                                cand.date_confidence = date_confidence or ""
                                updated = True
                        if _newer_source_update(date_updated, getattr(cand, "date_updated", "")):
                            cand.date_updated = date_updated
                            updated = True
                        if industry_tags_json != (getattr(cand, "industry_tags", "") or "[]"):
                            cand.industry_tags = industry_tags_json
                            updated = True
                        if ecosystem_tags_json != (getattr(cand, "ecosystem_tags", "") or "[]"):
                            cand.ecosystem_tags = ecosystem_tags_json
                            updated = True
                        if overall_score and (not cand.overall_score or overall_score > cand.overall_score):
                            cand.overall_score = overall_score
                            cand.technical_score = technical_score
                            cand.leadership_score = leadership_score
                            cand.platform_building_score = platform_building_score
                            cand.comp_potential_score = comp_potential_score
                            cand.company_trajectory_score = company_trajectory_score
                            cand.culture_fit_score = culture_fit_score
                            cand.career_progression_score = career_progression_score
                            cand.recommendation = recommendation
                            cand.score_source = score_source
                            cand.score_reasoning = score_reasoning
                            cand.key_strengths = key_strengths if isinstance(key_strengths, str) else json.dumps(key_strengths or [])
                            cand.key_gaps = key_gaps if isinstance(key_gaps, str) else json.dumps(key_gaps or [])
                            cand.score_evidence_json = score_evidence_json
                            updated = True
                        if len(description) > len(cand.description or ""):
                            cand.description = description
                            updated = True
                        if cover_letter and not cand.cover_letter:
                            cand.cover_letter = cover_letter
                            updated = True
                        if company_intel_json and not cand.company_intel_json:
                            cand.company_intel_json = company_intel_json
                            updated = True
                        if resume_tweaks_json and not cand.resume_tweaks_json:
                            cand.resume_tweaks_json = resume_tweaks_json
                            updated = True
                        if evaluation_report_json and not cand.evaluation_report_json:
                            cand.evaluation_report_json = evaluation_report_json
                            updated = True
                        if search_run_id and cand.search_run_id != search_run_id:
                            cand.search_run_id = search_run_id
                            updated = True
                        if workspace_id and cand.workspace_id != workspace_id:
                            cand.workspace_id = workspace_id
                            updated = True
                        if updated:
                            cand.updated_at = _utcnow()
                            session.commit()
                        session.refresh(cand)
                        session.expunge(cand)
                        return cand

        # Normalize key_strengths/key_gaps: accept list or JSON string
        if isinstance(key_strengths, list):
            key_strengths = json.dumps(key_strengths)
        elif key_strengths is None:
            key_strengths = "[]"

        if isinstance(key_gaps, list):
            key_gaps = json.dumps(key_gaps)
        elif key_gaps is None:
            key_gaps = "[]"

        from job_finder.us_states import state_codes_field

        record = ApplicationRecord(
            job_title=job_title,
            company=company,
            location=location,
            state_codes=state_codes_field(location),
            remote_scope=_remote_scope_field(location, job_title),
            employment_type=employment_type,
            job_url=job_url,
            source=source,
            industry_tags=industry_tags_json,
            ecosystem_tags=ecosystem_tags_json,
            last_seen_at=_utcnow(),
            description=description,
            is_remote=is_remote,
            salary_min=salary_min,
            salary_max=salary_max,
            salary_currency=salary_currency,
            salary_period=salary_period,
            salary_min_annualized=salary_min_annualized,
            salary_max_annualized=salary_max_annualized,
            salary_source=salary_source,
            date_posted=date_posted or "",
            date_confidence=date_confidence or "",
            date_updated=date_updated or "",
            overall_score=overall_score,
            technical_score=technical_score,
            leadership_score=leadership_score,
            platform_building_score=platform_building_score,
            comp_potential_score=comp_potential_score,
            company_trajectory_score=company_trajectory_score,
            culture_fit_score=culture_fit_score,
            career_progression_score=career_progression_score,
            recommendation=recommendation,
            score_source=score_source,
            rank_score=rank_score,
            rank_source=rank_source,
            match_bucket=match_bucket,
            match_reasons_json=match_reasons_json,
            score_reasoning=score_reasoning,
            key_strengths=key_strengths,
            key_gaps=key_gaps,
            score_evidence_json=score_evidence_json,
            funding_stage=funding_stage,
            total_funding=total_funding,
            employee_count=employee_count,
            company_intel_json=company_intel_json or "",
            cover_letter=cover_letter,
            resume_tweaks_json=resume_tweaks_json,
            evaluation_report_json=evaluation_report_json or "",
            application_method=application_method,
            profile=profile,
            company_type=company_type,
            work_type=work_type,
            notes=notes,
            search_run_id=search_run_id,
            # Stamp the original-discovery run on first insert. Never touched
            # again — this is the immutable answer to "which run found this
            # job first?"
            first_seen_run_id=search_run_id,
            workspace_id=workspace_id,
            vertical=vertical,
            event_start=event_start,
            event_end=event_end,
            is_rolling=is_rolling,
            first_quest_ok=first_quest_ok,
            quest_json=quest_json,
        )
        session.add(record)
        session.commit()
        session.refresh(record)
        session.expunge(record)
        return record
    except Exception as exc:
        session.rollback()
        # Handle duplicate URL race condition gracefully
        if "UNIQUE constraint" in str(exc) and job_url:
            logger.debug("Duplicate job_url, returning existing: %s", job_url[:80])
            try:
                existing = session.query(ApplicationRecord).filter_by(job_url=job_url).first()
                if existing:
                    session.refresh(existing)
                    session.expunge(existing)
                    return existing
            except Exception:
                pass
            return None
        raise
    finally:
        _close_session()


def save_application_ranks(
    ranked_jobs: list[dict],
    *,
    workspace_id: str | None = None,
) -> int:
    """Persist internal retrieval order for explicitly identified career rows."""
    updates = [job for job in ranked_jobs if job.get("db_id")]
    if not updates:
        return 0
    session = get_session()
    try:
        ids = [int(job["db_id"]) for job in updates]
        query = session.query(ApplicationRecord).filter(
            ApplicationRecord.id.in_(ids),
            ApplicationRecord.vertical == "career",
        )
        if workspace_id is not None:
            query = query.filter(ApplicationRecord.workspace_id == workspace_id)
        rows = {row.id: row for row in query.all()}
        for job in updates:
            row = rows.get(int(job["db_id"]))
            if row is None:
                continue
            row.rank_score = job.get("rank_score")
            row.rank_source = job.get("rank_source")
            row.match_bucket = job.get("match_bucket")
            row.match_reasons_json = json.dumps(job.get("match_reasons") or [])
        session.commit()
        return len(rows)
    except Exception:
        session.rollback()
        raise
    finally:
        _close_session()


def update_application_status(
    application_id: int,
    status: str,
    notes: str | None = None,
) -> ApplicationRecord | None:
    """Update the status of an application."""
    session = get_session()
    try:
        record = session.query(ApplicationRecord).filter_by(id=application_id).first()
        if record:
            record.status = status
            record.updated_at = _utcnow()
            if status == "applied":
                record.date_applied = _utcnow()
            if notes:
                existing = record.notes or ""
                timestamp = _utcnow().strftime("%Y-%m-%d %H:%M")
                record.notes = f"{existing}\n[{timestamp}] {notes}".strip()
            session.commit()
            session.refresh(record)
            session.expunge(record)
        return record
    except Exception:
        session.rollback()
        raise
    finally:
        _close_session()


def get_all_applications(
    status: str | None = None,
    min_score: float | None = None,
    profile: str | None = None,
    company_type: str | None = None,
    workspace_id: str | None = None,
    verticals: list[str] | None = None,
) -> list[ApplicationRecord]:
    """Retrieve applications with optional filters (career only by default)."""
    session = get_session()
    try:
        query = scoped_applications(session, verticals)
        if profile:
            query = query.filter(ApplicationRecord.profile == profile)
        if workspace_id:
            query = query.filter(ApplicationRecord.workspace_id == workspace_id)
        if status:
            query = query.filter(ApplicationRecord.status == status)
        if min_score is not None:
            query = query.filter(ApplicationRecord.overall_score >= min_score)
        if company_type:
            query = query.filter(ApplicationRecord.company_type == company_type)
        results = query.order_by(ApplicationRecord.overall_score.desc()).all()
        session.expunge_all()
        return results
    finally:
        _close_session()


def purge_non_matching_locations(
    preferred_states: list[str] | None = None,
    preferred_cities: list[str] | None = None,
    preferred_locations: list[str] | None = None,
    preferred_places: list[dict] | None = None,
    include_remote: bool = True,
    remote_only: bool = False,
    preferred_countries: list[str] | None = None,
    profile: str | None = None,
    workspace_id: str | None = None,
) -> int:
    """Delete existing records that don't match location preferences.

    Remote jobs are kept unless ``preferred_countries`` scopes them to a
    country (then explicitly-foreign remote is dropped, matching the live
    filter). Scoped like save_application: a ``workspace_id`` owns exactly
    its rows; without one, only legacy NULL-workspace rows for ``profile``
    are considered. Returns the number of deleted records.
    """
    if (
        not preferred_states and not preferred_cities and not preferred_locations
        and not preferred_places and not preferred_countries
        and include_remote and not remote_only
    ):
        return 0

    from job_finder.company_classifier import (
        classify_work_type,
        location_matches_preferences,
    )

    session = get_session()
    try:
        # Career rows only: this purge runs on every pipeline run, and a NYC
        # taping or study session must never be deleted by SF job preferences.
        query = scoped_applications(session)
        # Workspaces share profile names ("workspace"), so a missing
        # workspace_id must mean the legacy NULL-workspace rows, never
        # every workspace with this profile.
        if workspace_id:
            query = query.filter(ApplicationRecord.workspace_id == workspace_id)
        else:
            query = query.filter(ApplicationRecord.workspace_id.is_(None))
            if profile:
                query = query.filter(ApplicationRecord.profile == profile)
        records = query.all()
        deleted = 0
        for rec in records:
            # Use stored work_type when available; otherwise re-classify
            # from location + description to avoid stale is_remote flags.
            wt = rec.work_type or classify_work_type(
                rec.location or "",
                rec.description or "",
                rec.is_remote or False,
            )
            if not location_matches_preferences(
                rec.location or "",
                rec.is_remote or False,
                preferred_states,
                preferred_cities,
                preferred_locations,
                remote_only=remote_only,
                include_remote=include_remote,
                work_type=wt,
                preferred_places=preferred_places,
                preferred_countries=preferred_countries,
                title=rec.job_title or "",
            ):
                session.delete(rec)
                deleted += 1
        session.commit()
        return deleted
    except Exception:
        session.rollback()
        raise
    finally:
        _close_session()


def purge_non_matching_roles(
    target_roles: list[str],
    profile: str | None = None,
    workspace_id: str | None = None,
    *,
    match_mode: str = "all_significant",
    include_founding: bool = False,
    strictness: str = "balanced",
    allow_crypto_rescue: bool = False,
) -> int:
    """Delete existing records whose titles don't match any target role.

    Uses ``job_passes_role_filter`` — the SAME predicate the in-memory pipeline
    filter (``JobFinderPipeline.filter_by_role``) uses — so the purge can never
    delete a crypto/founding/place-bound record the live search just kept.
    Pass the resolved filter settings (match_mode/include_founding/strictness)
    from the caller; the defaults mirror the 'balanced' preset.
    Scoped like save_application: a ``workspace_id`` owns exactly its rows;
    without one, only legacy NULL-workspace rows for ``profile`` are
    considered. Returns the number of deleted records.
    """
    if not target_roles:
        return 0

    from job_finder.tools.scrapers._utils import job_passes_role_filter

    session = get_session()
    try:
        # Career rows only: quest titles never match job roles and must survive.
        query = scoped_applications(session)
        if workspace_id:
            query = query.filter(ApplicationRecord.workspace_id == workspace_id)
        else:
            query = query.filter(ApplicationRecord.workspace_id.is_(None))
            if profile:
                query = query.filter(ApplicationRecord.profile == profile)
        records = query.all()
        deleted = 0
        for rec in records:
            job = {
                "title": rec.job_title or "",
                "source": rec.source or "",
                "company": rec.company or "",
                "is_remote": bool(rec.is_remote),
                "description": rec.description or "",
            }
            if not job_passes_role_filter(
                job, target_roles,
                match_mode=match_mode,
                include_founding=include_founding,
                strictness=strictness,
                allow_crypto_rescue=allow_crypto_rescue,
            ):
                session.delete(rec)
                deleted += 1
        session.commit()
        return deleted
    except Exception:
        session.rollback()
        raise
    finally:
        _close_session()


def backfill_company_types() -> int:
    """Classify existing records that have company_type='Unknown' or NULL."""
    from job_finder.company_classifier import classify_company

    session = get_session()
    try:
        # Career rows only: a show or study sponsor is not a hiring company.
        records = scoped_applications(session).filter(
            (ApplicationRecord.company_type == "Unknown")
            | (ApplicationRecord.company_type == None)  # noqa: E711
        ).all()
        updated = 0
        for rec in records:
            ct = classify_company(
                rec.company or "",
                rec.funding_stage,
                rec.total_funding,
                rec.employee_count,
            )
            if ct != "Unknown":
                rec.company_type = ct
                updated += 1
        session.commit()
        return updated
    except Exception:
        session.rollback()
        raise
    finally:
        _close_session()


def backfill_scores(
    profile: str | None = None,
    progress: Callable[[str], None] | None = None,
    workspace_id: str | None = None,
) -> int:
    """Score all DB records that have NULL overall_score.

    Uses keyword-based scoring (no LLM required). Loads the resume once
    and scores each unscored record against it. Records that fail to score
    are skipped so one bad record does not block the rest.

    Returns the number of records successfully scored.
    """
    from job_finder.scoring import score_job_basic
    from job_finder.tools.resume_parser_tool import parse_resume
    from job_finder.pipeline import _load_search_config

    config = _load_search_config(profile)

    # Load resume text once for all scoring
    resume_text = parse_resume("", profile=profile or "default")
    if not resume_text:
        logger.warning("backfill_scores: no resume found for profile=%s", profile)
        if progress:
            progress("No resume found — cannot score jobs")
        return 0

    session = get_session()
    try:
        # Career rows only: resume scoring makes no sense on quest rows.
        query = scoped_applications(session).filter(
            ApplicationRecord.overall_score == None  # noqa: E711
        )
        if profile:
            query = query.filter(ApplicationRecord.profile == profile)
        if workspace_id:
            query = query.filter(ApplicationRecord.workspace_id == workspace_id)
        records = query.all()

        if not records:
            if progress:
                progress("No unscored records found")
            return 0

        if progress:
            progress(f"Backfilling scores for {len(records)} unscored jobs...")

        scored = 0
        for i, rec in enumerate(records, 1):
            try:
                score_data = score_job_basic(
                    job_description=rec.description or "",
                    resume_text=resume_text,
                    job_title=rec.job_title or "",
                    company=rec.company or "",
                    company_type=rec.company_type or "Unknown",
                    salary_min=rec.salary_min,
                    salary_max=rec.salary_max,
                    salary_period=rec.salary_period or "",
                    is_remote=rec.is_remote or False,
                    config=config,
                )

                rec.overall_score = score_data["overall_score"]
                rec.technical_score = score_data["technical_score"]
                rec.leadership_score = score_data["leadership_score"]
                rec.platform_building_score = score_data["platform_building_score"]
                rec.comp_potential_score = score_data["comp_potential_score"]
                rec.company_trajectory_score = score_data["company_trajectory_score"]
                rec.culture_fit_score = score_data["culture_fit_score"]
                rec.career_progression_score = score_data["career_progression_score"]
                rec.recommendation = score_data["recommendation"]
                rec.score_source = score_data.get("score_source", "keyword")
                rec.score_reasoning = score_data.get("score_reasoning", "")
                rec.key_strengths = json.dumps(score_data.get("key_strengths", []))
                rec.key_gaps = json.dumps(score_data.get("key_gaps", []))
                evidence = score_data.get("score_evidence")
                rec.score_evidence_json = json.dumps(evidence) if evidence else ""
                rec.updated_at = _utcnow()
                scored += 1

                if progress and (i % 10 == 0 or i == len(records)):
                    progress(f"Scored {i}/{len(records)} jobs")
            except Exception:
                logger.warning(
                    "backfill_scores: failed to score record id=%s (%s @ %s)",
                    rec.id, rec.job_title, rec.company,
                    exc_info=True,
                )
                continue

        session.commit()

        if progress:
            progress(f"Backfill complete — scored {scored} jobs")

        return scored
    except Exception:
        session.rollback()
        raise
    finally:
        _close_session()


# Registers watched_pages on Base.metadata (create_all + alembic parity).
from job_finder.models.watched_pages import WatchedPageRecord  # noqa: E402,F401
