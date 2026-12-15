"""Scene turns have no conversation, and a turn records its workflow.

Revision ID: 0007_scene_turns
Revises: 0006_conversation_workflow
Create Date: 2026-12-13

A turn written before these columns takes its workflow from its conversation,
chat or narrative, and has no unit. A scene run stores a null conversation id.

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_scene_turns"
down_revision: str | Sequence[str] | None = "0006_conversation_workflow"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "turns",
        sa.Column("workflow", sa.Text(), nullable=False, server_default="chat"),
    )
    op.add_column(
        "turns",
        sa.Column("unit_id", sa.Text(), nullable=False, server_default=""),
    )
    # A chat turn takes its workflow from the conversation. The column default
    # is only the fallback for a row whose conversation is already gone.
    op.execute(
        sa.text(
            "UPDATE turns SET workflow = ("
            "SELECT conversations.workflow FROM conversations "
            "WHERE conversations.conversation_id = turns.conversation_id"
            ") WHERE conversation_id IS NOT NULL"
        )
    )
    with op.batch_alter_table("turns") as batch:
        batch.alter_column("conversation_id", existing_type=sa.Text(), nullable=True)


def downgrade() -> None:
    with op.batch_alter_table("turns") as batch:
        batch.alter_column("conversation_id", existing_type=sa.Text(), nullable=False)
    op.drop_column("turns", "unit_id")
    op.drop_column("turns", "workflow")
