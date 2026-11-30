"""Call-log records, one row per call, in the call-log database.

Revision ID: call_log_0001_calls
Revises:
Create Date: 2026-11-29

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "call_log_0001_calls"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("call_log",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "calls",
        sa.Column("call_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("started_at", sa.Text(), nullable=False),
        sa.Column("run_id", sa.Text(), nullable=False),
        sa.Column("thread_id", sa.Text(), nullable=False),
        sa.Column("workflow_run_id", sa.Text(), nullable=False),
        sa.Column("story_id", sa.Text(), nullable=False),
        sa.Column("workflow", sa.Text(), nullable=False),
        sa.Column("node_id", sa.Text(), nullable=False),
        sa.Column("config_id", sa.Text(), nullable=False),
        sa.Column("parent_call_id", sa.Text(), nullable=False),
        # The whole record as JSON text. SQLite has no JSON storage class, and
        # reading the text ourselves lets one bad document be skipped.
        sa.Column("record", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("call_id"),
    )
    # Every list is this user's rows, newest started_at first. Filters are
    # equality on the columns above; this index is the order they share.
    op.create_index("ix_calls_user_started", "calls", ["user_id", "started_at"])


def downgrade() -> None:
    op.drop_index("ix_calls_user_started", table_name="calls")
    op.drop_table("calls")
