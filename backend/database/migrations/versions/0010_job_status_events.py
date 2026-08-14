"""Record every status a job has held.

Revision ID: 0010_job_status_events
Revises: 0009_job_started
Create Date: 2026-08-14

Adds ``job_status_events`` — the lifecycle as a history rather than a column —
and the two remaining stage timestamps on ``jobs``.

**The backfill is partial, and deliberately so.** Existing rows carry
``created_at``, ``accepted_at`` and ``started_at``, so those three events can be
stated as fact. Nothing records *when* a job was cancelled, so a pre-existing
cancellation gets an event with no honest timestamp — it is written at the row's
``updated_at``, which is the closest thing that exists, and marked in its note
as reconstructed rather than observed. A timeline that quietly invents times is
worse than one that admits where it came from.

``changed_by_user_id`` is filled in only where the answer is actually recorded:
``created_by_user_id`` for creation and ``accepted_by_user_id`` for acceptance.
Nothing stores who started a job, so those events are backfilled with a null
author rather than a guess.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_job_status_events"
down_revision: str | None = "0009_job_started"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BACKFILL_NOTE = "Reconstructed when the timeline was introduced"


def upgrade() -> None:
    """Create job_status_events, add the stage timestamps, and backfill."""
    op.add_column("jobs", sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("jobs", sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True))

    # The job_status type already exists — migration 0006 created it for
    # jobs.status. This must reference it, not define it again.
    #
    # It has to be the dialect-specific ENUM: the generic ``sa.Enum`` ignores
    # create_type=False and emits a second CREATE TYPE, which fails. Safe to
    # use here because migrations only ever run against PostgreSQL; the unit
    # tests build their SQLite schema from the models instead.
    job_status = postgresql.ENUM(
        "requested",
        "accepted",
        "in_progress",
        "ready",
        "delivered",
        "cancelled",
        name="job_status",
        create_type=False,
    )

    op.create_table(
        "job_status_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("from_status", job_status, nullable=True),
        sa.Column("to_status", job_status, nullable=False),
        sa.Column("changed_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_status_events")),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_job_status_events_job_id_jobs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_user_id"],
            ["users.id"],
            name=op.f("fk_job_status_events_changed_by_user_id_users"),
            ondelete="SET NULL",
        ),
    )
    op.create_index(
        "ix_job_status_events_job_id_occurred_at",
        "job_status_events",
        ["job_id", "occurred_at"],
        unique=False,
    )

    _backfill()


def _backfill() -> None:
    """Reconstruct the events the existing columns can prove.

    Skipped entirely on SQLite, which the unit tests use: they build the schema
    from the models rather than by migrating, so there is never anything to
    backfill there, and ``gen_random_uuid`` does not exist.
    """
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    # Creation. Every job has one, and created_by_user_id is the author when
    # there was one — a kiosk booking correctly leaves it null.
    op.execute(
        sa.text(
            """
            INSERT INTO job_status_events
                (id, job_id, from_status, to_status, changed_by_user_id, occurred_at,
                 created_at, updated_at)
            SELECT gen_random_uuid(), id, NULL, 'requested', created_by_user_id, created_at,
                   now(), now()
            FROM jobs
            """
        )
    )

    # Acceptance and start, where the timestamp says they happened.
    op.execute(
        sa.text(
            """
            INSERT INTO job_status_events
                (id, job_id, from_status, to_status, changed_by_user_id, occurred_at,
                 created_at, updated_at)
            SELECT gen_random_uuid(), id, 'requested', 'accepted', accepted_by_user_id,
                   accepted_at, now(), now()
            FROM jobs WHERE accepted_at IS NOT NULL
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO job_status_events
                (id, job_id, from_status, to_status, changed_by_user_id, occurred_at,
                 created_at, updated_at)
            SELECT gen_random_uuid(), id, 'accepted', 'in_progress', NULL, started_at,
                   now(), now()
            FROM jobs WHERE started_at IS NOT NULL
            """
        )
    )

    # Cancellation has no timestamp of its own anywhere. updated_at is the
    # nearest honest approximation, and the note says so rather than letting a
    # reader mistake it for an observation.
    op.execute(
        sa.text(
            """
            INSERT INTO job_status_events
                (id, job_id, from_status, to_status, changed_by_user_id, note, occurred_at,
                 created_at, updated_at)
            SELECT gen_random_uuid(), id,
                   CASE WHEN started_at IS NOT NULL THEN 'in_progress'::job_status
                        WHEN accepted_at IS NOT NULL THEN 'accepted'::job_status
                        ELSE 'requested'::job_status END,
                   'cancelled', NULL, :note, updated_at, now(), now()
            FROM jobs WHERE status = 'cancelled'
            """
        ).bindparams(note=BACKFILL_NOTE)
    )


def downgrade() -> None:
    """Drop the events table and the two stage timestamps."""
    op.drop_index("ix_job_status_events_job_id_occurred_at", table_name="job_status_events")
    op.drop_table("job_status_events")
    op.drop_column("jobs", "delivered_at")
    op.drop_column("jobs", "ready_at")
