"""Scene node configs named by a batch launch.

Revision ID: 0009_eval_scene_configs
Revises: 0008_eval_sets
Create Date: 2026-12-15

A batch written before these columns named no outline, critique, or rewrite
config. Empty means the launch left that node unnamed.

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_eval_scene_configs"
down_revision: str | Sequence[str] | None = "0008_eval_sets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "eval_batches",
        sa.Column("outline_config_id", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "eval_batches",
        sa.Column("critique_config_id", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "eval_batches",
        sa.Column("rewrite_config_id", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("eval_batches", "rewrite_config_id")
    op.drop_column("eval_batches", "critique_config_id")
    op.drop_column("eval_batches", "outline_config_id")
