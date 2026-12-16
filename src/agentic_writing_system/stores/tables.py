"""SQLAlchemy Core metadata for the application database."""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
)

metadata = MetaData()

users = Table(
    "users",
    metadata,
    Column("user_id", Text, primary_key=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

stories = Table(
    "stories",
    metadata,
    Column("story_id", Text, primary_key=True),
    Column(
        "owner_id",
        Text,
        ForeignKey("users.user_id"),
        nullable=False,
    ),
    Column("schema_version", Integer, nullable=False),
    Column("fields", JSON, nullable=False),
    Column("names", JSON, nullable=False),
    Column("revision", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

records = Table(
    "records",
    metadata,
    Column("seq", Integer, primary_key=True, autoincrement=True),
    Column(
        "story_id",
        Text,
        ForeignKey("stories.story_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("record_id", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("fields", JSON, nullable=False),
    Column("names", JSON, nullable=False),
    Column("revision", Integer, nullable=False),
    UniqueConstraint("story_id", "record_id", name="uq_records_story_record"),
)

config_documents = Table(
    "config_documents",
    metadata,
    Column("user_id", Text, ForeignKey("users.user_id"), primary_key=True),
    Column("document", JSON, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

conversations = Table(
    "conversations",
    metadata,
    Column("conversation_id", Text, primary_key=True),
    Column("user_id", Text, ForeignKey("users.user_id"), nullable=False),
    Column(
        "story_id",
        Text,
        ForeignKey("stories.story_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("workflow", Text, nullable=False, server_default="chat"),
)

turns = Table(
    "turns",
    metadata,
    Column("turn_id", Text, primary_key=True),
    Column(
        "conversation_id",
        Text,
        ForeignKey("conversations.conversation_id", ondelete="CASCADE"),
        nullable=True,
    ),
    Column("story_id", Text, nullable=False),
    Column("workflow", Text, nullable=False, server_default="chat"),
    Column("unit_id", Text, nullable=False, server_default=""),
    Column("user_id", Text, ForeignKey("users.user_id"), nullable=False),
    Column("run_id", Text, nullable=False),
    Column("workflow_run_id", Text, nullable=False),
    Column("instance_id", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("stop_requested_at", DateTime(timezone=True), nullable=True),
    Column("ended_by", Text, nullable=True),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    Column("error", Text, nullable=True),
)

fixtures = Table(
    "fixtures",
    metadata,
    Column("fixture_id", Text, primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("user_id", Text, ForeignKey("users.user_id"), nullable=False),
    Column("title", Text, nullable=False),
    Column("note", Text, nullable=False),
    Column("workflow", Text, nullable=False),
    Column("judge_targets", JSON, nullable=False),
    Column("starting_document", JSON, nullable=True),
    Column("messages", JSON, nullable=False),
    Column("expectations", JSON, nullable=False),
    Column("probes", JSON, nullable=False),
)

runs = Table(
    "runs",
    metadata,
    Column("eval_id", Text, primary_key=True),
    Column("user_id", Text, ForeignKey("users.user_id"), nullable=False),
    Column("status", Text, nullable=False),
    Column("fixture_id", Text, nullable=False),
    Column("fixture_version", Integer, nullable=False),
    Column("fixture_messages", JSON, nullable=False),
    Column("starting_document", JSON, nullable=True),
    Column("workflow", Text, nullable=False),
    Column("workflow_version", Text, nullable=False),
    Column("base_prompt_hash", Text, nullable=False),
    Column("config_id", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("temperature", JSON, nullable=True),
    Column("max_tokens", Integer, nullable=True),
    Column("reasoning_effort", Text, nullable=False),
    Column("prefix_hash", Text, nullable=False),
    Column("story_id", Text, nullable=False),
    Column("thread_id", Text, nullable=False),
    Column("workflow_run_id", Text, nullable=False),
    Column("bible_before", JSON, nullable=False),
    Column("bible_after", JSON, nullable=True),
    Column("workflow_call_ids", JSON, nullable=False),
    Column("usage", JSON, nullable=True),
    Column("price_snapshot", JSON, nullable=False),
    Column("tool_summary", JSON, nullable=True),
    Column("checks", JSON, nullable=False),
    Column("probes", JSON, nullable=False),
    Column("scores", JSON, nullable=False),
    Column("instance_id", Text, nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    Column("duration_ms", Integer, nullable=True),
    Column("error", Text, nullable=False),
    Column("judge_error", Text, nullable=False),
    Column("stop_requested", Integer, nullable=False),
    Column("comment", Text, nullable=False, server_default=""),
    Column("base_commit", Text, nullable=False, server_default=""),
    Column("batch_id", Text, nullable=False, server_default=""),
)

eval_sets = Table(
    "eval_sets",
    metadata,
    Column("set_id", Text, primary_key=True),
    Column("user_id", Text, ForeignKey("users.user_id"), nullable=False),
    Column("title", Text, nullable=False),
    Column("note", Text, nullable=False),
)

eval_set_members = Table(
    "eval_set_members",
    metadata,
    Column(
        "set_id",
        Text,
        ForeignKey("eval_sets.set_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("fixture_id", Text, primary_key=True),
    Column("position", Integer, nullable=False),
)

eval_batches = Table(
    "eval_batches",
    metadata,
    Column("batch_id", Text, primary_key=True),
    Column("user_id", Text, ForeignKey("users.user_id"), nullable=False),
    Column("set_id", Text, nullable=False),
    Column("fixture_ids", JSON, nullable=False),
    Column("comment", Text, nullable=False),
    Column("base_commit", Text, nullable=False),
    Column("config_id", Text, nullable=False),
    Column("judge_config_ids", JSON, nullable=False),
    Column("probe_config_ids", JSON, nullable=False),
    Column("outline_config_id", Text, nullable=False, server_default=""),
    Column("critique_config_id", Text, nullable=False, server_default=""),
    Column("rewrite_config_id", Text, nullable=False, server_default=""),
    Column("status", Text, nullable=False),
    Column("next_index", Integer, nullable=False),
    Column("instance_id", Text, nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=False),
)

commits = Table(
    "commits",
    metadata,
    Column("seq", Integer, primary_key=True, autoincrement=True),
    Column("commit_id", Text, unique=True, nullable=False),
    Column(
        "story_id",
        Text,
        ForeignKey("stories.story_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("user_id", Text, nullable=False),
    Column("committed_at", DateTime(timezone=True), nullable=False),
    Column("source", Text, nullable=False),
    Column("thread_id", Text, nullable=True),
    Column("run_id", Text, nullable=True),
    Column("tool_call_id", Text, nullable=True),
    Column("reverts", JSON, nullable=False),
    Column("changes", JSON, nullable=False),
)

__all__ = [
    "commits",
    "config_documents",
    "conversations",
    "eval_batches",
    "eval_set_members",
    "eval_sets",
    "fixtures",
    "metadata",
    "records",
    "runs",
    "stories",
    "turns",
    "users",
]
