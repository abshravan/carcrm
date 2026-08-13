"""Baseline revision.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-08-13

Creates no tables. Milestone 0 has no domain models, but the migration chain
needs a root: without it the first real migration has no ``down_revision`` to
anchor to, and ``alembic upgrade head`` cannot be exercised until Milestone 1.
Enabling ``pgcrypto`` here means UUID defaults are available to every later
revision without each one re-checking.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Enable the extensions later migrations rely on."""
    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto"')


def downgrade() -> None:
    """Drop the extensions enabled by :func:`upgrade`."""
    op.execute('DROP EXTENSION IF EXISTS "pgcrypto"')
