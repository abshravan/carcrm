"""Record who is working on each job.

Revision ID: 0008_job_assignments
Revises: 0007_job_acceptance
Create Date: 2026-08-13

A row per spell of work: opened when an advisor puts a technician on a job,
closed when they come off it. Reassignment is a close followed by an open, so
the previous technician survives instead of being overwritten.

Three constraints carry the meaning:

* ``uq_job_assignments_one_active_per_job`` is a **partial** unique index —
  unique among the rows where ``unassigned_at IS NULL``. A plain unique
  constraint on ``job_id`` would forbid exactly the history this table exists
  to keep. It is in the database rather than only in the service because a
  reassignment is two statements, and two advisors pressing Assign at the same
  moment would otherwise leave a job with two technicians and no error.
* ``technician_id`` is ``ON DELETE RESTRICT``, deliberately unlike the
  ``SET NULL`` used on ``jobs.created_by_user_id``. Those columns are context;
  this one is the subject. A row saying somebody unspecified worked on
  something is worse than no row, so deleting a technician who has touched work
  fails loudly. Deactivating the account is the normal path and is unaffected.
* ``ck_job_assignments_ended_after_it_started`` stops a spell of work ending
  before it began. Cheap, and the alternative is a negative duration surfacing
  in a Milestone 13 report months later.

New table, so no backfill: no job has ever had a technician on it.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Spelled out here rather than imported from the model. A migration is a
# historical record: it has to keep describing what it did on the day it ran,
# even after the model has moved on. The model carries the same predicate, and
# the autogenerate drift check is what keeps the two honest.
ACTIVE_ONLY = "unassigned_at IS NULL"

revision: str = "0008_job_assignments"
down_revision: str | None = "0007_job_acceptance"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the job_assignments table."""
    op.create_table(
        "job_assignments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("technician_id", sa.Uuid(), nullable=False),
        sa.Column("assigned_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("unassigned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_assignments")),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_job_assignments_job_id_jobs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["technician_id"],
            ["users.id"],
            name=op.f("fk_job_assignments_technician_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by_user_id"],
            ["users.id"],
            name=op.f("fk_job_assignments_assigned_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "unassigned_at IS NULL OR unassigned_at >= assigned_at",
            name=op.f("ck_job_assignments_ended_after_it_started"),
        ),
    )
    op.create_index(
        "uq_job_assignments_one_active_per_job",
        "job_assignments",
        ["job_id"],
        unique=True,
        postgresql_where=sa.text(ACTIVE_ONLY),
        sqlite_where=sa.text(ACTIVE_ONLY),
    )
    op.create_index(
        "ix_job_assignments_technician_id", "job_assignments", ["technician_id"], unique=False
    )
    op.create_index("ix_job_assignments_job_id", "job_assignments", ["job_id"], unique=False)


def downgrade() -> None:
    """Drop the job_assignments table."""
    op.drop_index("ix_job_assignments_job_id", table_name="job_assignments")
    op.drop_index("ix_job_assignments_technician_id", table_name="job_assignments")
    op.drop_index(
        "uq_job_assignments_one_active_per_job",
        table_name="job_assignments",
        postgresql_where=sa.text(ACTIVE_ONLY),
        sqlite_where=sa.text(ACTIVE_ONLY),
    )
    op.drop_table("job_assignments")
