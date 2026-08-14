"""Give each job a customer-facing tracking token.

Revision ID: 0011_job_tracking
Revises: 0010_job_status_events
Create Date: 2026-08-14

One nullable column holding the SHA-256 of the token in a customer's tracking
URL. Only the digest is stored, for the same reason as kiosk device tokens and
passwords: a leaked table should yield no working credential.

**No backfill, deliberately.** A token is only useful if somebody holds the
plaintext, and generating one here would produce hashes whose plaintext was
discarded the moment this migration finished — links that exist but that nobody
can follow. Jobs created before this migration simply have no link until staff
ask for one, which mints it on demand.

Unique rather than merely indexed: the token is the *only* credential on the
tracking page, so two jobs sharing one would be two customers seeing each
other's vehicle.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_job_tracking"
down_revision: str | None = "0010_job_status_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the tracking token digest to jobs."""
    op.add_column("jobs", sa.Column("tracking_token_hash", sa.String(length=64), nullable=True))
    # A unique *constraint*, not a unique index. Both do the job in
    # PostgreSQL, but the model declares ``unique=True`` on the column, which
    # SQLAlchemy renders as a constraint — and an index here makes every
    # autogenerate run propose swapping one for the other forever.
    op.create_unique_constraint(
        op.f("uq_jobs_tracking_token_hash"), "jobs", ["tracking_token_hash"]
    )


def downgrade() -> None:
    """Remove the tracking token digest."""
    op.drop_constraint(op.f("uq_jobs_tracking_token_hash"), "jobs", type_="unique")
    op.drop_column("jobs", "tracking_token_hash")
