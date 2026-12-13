"""A conversation belongs to one workflow, chat or narrative.

Revision ID: 0006_conversation_workflow
Revises: 0005_evaluations
Create Date: 2026-12-13

A row written before the column is chat, which is the arc planner. The
narrative planner does not continue that thread.

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_conversation_workflow"
down_revision: str | Sequence[str] | None = "0005_evaluations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column("workflow", sa.Text(), nullable=False, server_default="chat"),
    )


def downgrade() -> None:
    op.drop_column("conversations", "workflow")
