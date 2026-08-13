"""Record job acceptance.

Revision ID: 0007_job_acceptance
Revises: 0006_jobs
Create Date: 2026-08-13

Adds the three things reception records when it takes a job in: who accepted
it, when, and when the customer can expect it back.

``accepted_by_user_id`` is ``ON DELETE SET NULL`` for the same reason as
``created_by_user_id`` — staff leave, and a departed receptionist must not block
deleting their account or take the job's history with them.

All three columns are nullable, so this migration needs no backfill: existing
jobs are simply ones nobody has accepted yet, which is exactly true.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_job_acceptance"
down_revision: str | None = "0006_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the acceptance columns to jobs."""
    op.add_column("jobs", sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("jobs", sa.Column("accepted_by_user_id", sa.Uuid(), nullable=True))
    op.add_column("jobs", sa.Column("estimated_completion", sa.Date(), nullable=True))
    op.create_foreign_key(
        op.f("fk_jobs_accepted_by_user_id_users"),
        "jobs",
        "users",
        ["accepted_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Remove the acceptance columns."""
    op.drop_constraint(op.f("fk_jobs_accepted_by_user_id_users"), "jobs", type_="foreignkey")
    op.drop_column("jobs", "estimated_completion")
    op.drop_column("jobs", "accepted_by_user_id")
    op.drop_column("jobs", "accepted_at")
