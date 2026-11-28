"""applications.employment_type: the stated contract terms of a posting.

Find Work could not show contract roles: the board's own job type was dropped
at save time. The type ('contract'/'contract_to_hire'/'temp'/'') is classified
in Python at save time (job_finder.employment); this migration adds the column
and backfills career rows with the same classifier, so the contract filter
works on rows saved before it existed.

Revision ID: e5f1a7c3b9d2
Revises: c3d8a6f1e2b9
Create Date: 2026-11-28
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e5f1a7c3b9d2"
down_revision = "c3d8a6f1e2b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "applications",
        sa.Column("employment_type", sa.String(length=20), server_default="", nullable=True),
    )
    op.create_index("ix_applications_employment_type", "applications", ["employment_type"])

    import sys
    from pathlib import Path

    src = str(Path(__file__).resolve().parents[3] / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from job_finder.employment import classify_employment

    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, job_title, description FROM applications "
            "WHERE COALESCE(vertical, 'career') = 'career'"
        )
    ).fetchall()
    for _id, title, description in rows:
        kind = classify_employment(title, description)
        if kind:
            bind.execute(
                sa.text("UPDATE applications SET employment_type = :k WHERE id = :i"),
                {"k": kind, "i": _id},
            )


def downgrade() -> None:
    op.drop_index("ix_applications_employment_type", table_name="applications")
    op.drop_column("applications", "employment_type")
