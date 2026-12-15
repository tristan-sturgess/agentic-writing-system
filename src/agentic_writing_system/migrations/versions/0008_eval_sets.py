"""Eval sets, batches, and the launch fields on a run.

Revision ID: 0008_eval_sets
Revises: 0007_scene_turns
Create Date: 2026-12-15

A run written before these columns has an empty comment, base commit, and
batch id. A single-fixture run keeps the batch id empty.

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_eval_sets"
down_revision: str | Sequence[str] | None = "0007_scene_turns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "runs",
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "runs",
        sa.Column("base_commit", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "runs",
        sa.Column("batch_id", sa.Text(), nullable=False, server_default=""),
    )
    op.create_table(
        "eval_sets",
        sa.Column("set_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("set_id"),
    )
    op.create_table(
        "eval_set_members",
        sa.Column("set_id", sa.Text(), nullable=False),
        sa.Column("fixture_id", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["set_id"], ["eval_sets.set_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("set_id", "fixture_id"),
    )
    op.create_table(
        "eval_batches",
        sa.Column("batch_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("set_id", sa.Text(), nullable=False),
        sa.Column("fixture_ids", sa.JSON(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("base_commit", sa.Text(), nullable=False),
        sa.Column("config_id", sa.Text(), nullable=False),
        sa.Column("judge_config_ids", sa.JSON(), nullable=False),
        sa.Column("probe_config_ids", sa.JSON(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("next_index", sa.Integer(), nullable=False),
        sa.Column("instance_id", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('running', 'finished', 'cancelled')",
            name="ck_eval_batches_status",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("batch_id"),
    )


def downgrade() -> None:
    op.drop_table("eval_batches")
    op.drop_table("eval_set_members")
    op.drop_table("eval_sets")
    op.drop_column("runs", "batch_id")
    op.drop_column("runs", "base_commit")
    op.drop_column("runs", "comment")
