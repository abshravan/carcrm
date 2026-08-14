"""Record when work actually started.

Revision ID: 0009_job_started
Revises: 0008_job_assignments
Create Date: 2026-08-14

One nullable column. ``started_at`` is when a technician picked the job up,
which is not the same as ``accepted_at`` (when reception took the vehicle in)
or as the assignment's ``assigned_at`` (when an advisor gave it to somebody).

The three are routinely days apart, and none can be reconstructed from the
others — a job accepted on Monday, given to Sam on Tuesday and started on
Thursday has three different answers to "when did this begin?". Milestone 13
reports on where the time goes, so all three are recorded as they happen.

Nullable with no backfill: every existing job is at most ``accepted``, and an
accepted job has by definition not been started.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_job_started"
down_revision: str | None = "0008_job_assignments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the started_at column to jobs."""
    op.add_column("jobs", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Remove the started_at column."""
    op.drop_column("jobs", "started_at")
