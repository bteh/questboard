"""Backfill applications.employment_type on rows saved before it existed.

The desktop app migrates with _migrate_db (ALTER TABLE), which adds the
column empty. Without this, every contract role already on a board would stay
invisible to the contract filter until its source re-listed it. Runs once per
version; bump the version when job_finder.employment learns a new rule that
old rows should get.

Old rows lost the board's job type at save time, so only the title and
description can speak for them here.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import inspect, text

logger = logging.getLogger(__name__)

EMPLOYMENT_TYPE_REPAIR_NAME = "employment_type"
EMPLOYMENT_TYPE_REPAIR_VERSION = 1

_REQUIRED_COLS = {"id", "job_title", "description", "employment_type"}


def _applied_version(conn) -> int:
    conn.execute(text(
        "CREATE TABLE IF NOT EXISTS data_repairs ("
        "name VARCHAR(64) PRIMARY KEY, "
        "version INTEGER NOT NULL, "
        "applied_at VARCHAR(40) DEFAULT '')"
    ))
    row = conn.execute(
        text("SELECT version FROM data_repairs WHERE name = :n"),
        {"n": EMPLOYMENT_TYPE_REPAIR_NAME},
    ).fetchone()
    return int(row[0]) if row else 0


def _record_version(conn) -> None:
    params = {
        "n": EMPLOYMENT_TYPE_REPAIR_NAME,
        "v": EMPLOYMENT_TYPE_REPAIR_VERSION,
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


def _scan(conn, *, has_vertical: bool) -> int:
    from job_finder.employment import classify_employment

    career = " AND COALESCE(vertical, 'career') = 'career'" if has_vertical else ""
    rows = conn.execute(text(
        "SELECT id, job_title, description FROM applications "
        f"WHERE COALESCE(employment_type, '') = ''{career}"
    )).fetchall()
    changed = 0
    for row in rows:
        kind = classify_employment(row.job_title, row.description)
        if not kind:
            continue
        conn.execute(
            text("UPDATE applications SET employment_type = :k WHERE id = :i"),
            {"k": kind, "i": row.id},
        )
        changed += 1
    return changed


def repair_employment_types(engine, *, force: bool = False) -> int:
    """Classify untagged career rows once. Returns how many got a type."""
    inspector = inspect(engine)
    if "applications" not in inspector.get_table_names():
        return 0
    columns = {column["name"] for column in inspector.get_columns("applications")}
    with engine.begin() as conn:
        if _applied_version(conn) >= EMPLOYMENT_TYPE_REPAIR_VERSION and not force:
            return 0
        changed = (
            _scan(conn, has_vertical="vertical" in columns)
            if _REQUIRED_COLS.issubset(columns)
            else 0
        )
        _record_version(conn)
        return changed
