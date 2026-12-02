"""Relabel stored remote rows whose description states a hybrid policy.

Built In's TELECOMMUTE flag is trusted like an ATS remote flag, so rows such
as Berkshire Hathaway Homestate's Bay Area manager role (Dec 2 2026) were
saved remote although the posting caps work from home at two days a week.
The classifier now lets a stated hybrid policy beat the flag, but the
re-scrape path never refreshes is_remote on an existing row, so stored rows
need this one pass. Runs once per version; bump the version when
company_classifier.states_hybrid_policy learns a new rule old rows should get.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import inspect, text

logger = logging.getLogger(__name__)

HYBRID_POLICY_REPAIR_NAME = "hybrid_policy"
HYBRID_POLICY_REPAIR_VERSION = 1

_REQUIRED_COLS = {"id", "description", "is_remote", "work_type"}


def _applied_version(conn) -> int:
    conn.execute(text(
        "CREATE TABLE IF NOT EXISTS data_repairs ("
        "name VARCHAR(64) PRIMARY KEY, "
        "version INTEGER NOT NULL, "
        "applied_at VARCHAR(40) DEFAULT '')"
    ))
    row = conn.execute(
        text("SELECT version FROM data_repairs WHERE name = :n"),
        {"n": HYBRID_POLICY_REPAIR_NAME},
    ).fetchone()
    return int(row[0]) if row else 0


def _record_version(conn) -> None:
    params = {
        "n": HYBRID_POLICY_REPAIR_NAME,
        "v": HYBRID_POLICY_REPAIR_VERSION,
        "t": datetime.now(timezone.utc).isoformat(),
    }
    updated = conn.execute(
        text("UPDATE data_repairs SET version = :v, applied_at = :t WHERE name = :n"),
        params,
    )
    if updated.rowcount == 0:
        conn.execute(
            text("INSERT INTO data_repairs (name, version, applied_at) VALUES (:n, :v, :t)"),
            params,
        )


def _scan(conn) -> int:
    from job_finder.company_classifier import states_hybrid_policy

    rows = conn.execute(text(
        "SELECT id, description FROM applications "
        "WHERE COALESCE(work_type, '') = 'remote' OR is_remote = 1"
    )).fetchall()
    changed = 0
    for row in rows:
        if not states_hybrid_policy(row.description or ""):
            continue
        # updated_at stays put: the user's log sorts by it and a data repair
        # must not reshuffle their board.
        conn.execute(
            text("UPDATE applications SET work_type = 'hybrid', is_remote = 0 WHERE id = :i"),
            {"i": row.id},
        )
        changed += 1
    return changed


def repair_hybrid_policy(engine, *, force: bool = False) -> int:
    """Relabel stored remote rows with a stated hybrid policy once. Returns rows changed."""
    inspector = inspect(engine)
    if "applications" not in inspector.get_table_names():
        return 0
    columns = {column["name"] for column in inspector.get_columns("applications")}
    with engine.begin() as conn:
        if _applied_version(conn) >= HYBRID_POLICY_REPAIR_VERSION and not force:
            return 0
        changed = _scan(conn) if _REQUIRED_COLS.issubset(columns) else 0
        _record_version(conn)
        return changed
