"""Re-scope stored rows whose remote region lived in the title.

Until Oct 12 2026 remote_scope was read from the location alone, so Arbeitnow's
KD Pharma "Business Intelligence Manager (m/f/d) | Remote (Europe) |
Full-time" at "Bexbach" was stored with an empty scope and the board's place
filter kept it for a Los Angeles + US-remote seeker. Save now reads the title
when the location is silent; this repair applies the same rule
(remote_scope.classify_remote_scope) to rows already stored.

v2 (Nov 30 2026): a broad region location now defers to a country in the
title, so TRM Labs "... Data Platform (Canada)" at "North America" was stored
as "us" and must become "intl"; "South America" became an international
region. v2 re-judges empty and "us" scopes. classify_remote_scope is the only
writer of the column, so a re-judged row changes only where the rule changed;
a specific US place in the location still keeps "us", and a scope is never
cleared.

The version marker is stamped only once the table holds rows, so a fresh
install does not mark the repair done before any data arrives.

Own module by the same rule as the other repairs: maintenance.py is past its
size budget.
"""

from __future__ import annotations

import logging

from sqlalchemy import inspect, text

from job_finder.models.company_tier_repair import _applied_version, _record_version

logger = logging.getLogger(__name__)

REMOTE_SCOPE_TITLE_REPAIR_NAME = "remote_scope_from_title"
REMOTE_SCOPE_TITLE_REPAIR_VERSION = 2

_REQUIRED_COLS = frozenset({"id", "job_title", "location", "remote_scope"})


def _scan(conn) -> int:
    from job_finder.remote_scope import classify_remote_scope

    rows = conn.execute(text(
        "SELECT id, location, job_title, remote_scope FROM applications "
        "WHERE (remote_scope IS NULL OR remote_scope IN ('', 'us')) "
        "AND job_title IS NOT NULL AND job_title != ''"
    )).fetchall()

    changed = 0
    for row_id, location, title, stored in rows:
        scope = classify_remote_scope(location, title=title)
        if not scope or scope == (stored or ""):
            continue
        # updated_at stays untouched so the repair does not reshuffle the log.
        conn.execute(
            text("UPDATE applications SET remote_scope = :s WHERE id = :i"),
            {"s": scope, "i": row_id},
        )
        changed += 1
    return changed


def repair_remote_scope_from_titles(engine, *, force: bool = False) -> int:
    """Re-judge empty and "us" remote_scope rows; returns the number changed."""
    inspector = inspect(engine)
    names = inspector.get_table_names()
    ready = "applications" in names and _REQUIRED_COLS.issubset(
        {c["name"] for c in inspector.get_columns("applications")}
    )

    with engine.begin() as conn:
        if (
            _applied_version(conn, REMOTE_SCOPE_TITLE_REPAIR_NAME)
            >= REMOTE_SCOPE_TITLE_REPAIR_VERSION
            and not force
        ):
            return 0
        # A fresh install runs startup repairs before its first row exists.
        # Stamping the marker then would skip rows a later import or restored
        # backup brings in, so the marker waits until there is data to judge.
        if not ready or conn.execute(text("SELECT 1 FROM applications LIMIT 1")).fetchone() is None:
            return 0
        changed = _scan(conn)
        _record_version(conn, REMOTE_SCOPE_TITLE_REPAIR_NAME, REMOTE_SCOPE_TITLE_REPAIR_VERSION)
        return changed
