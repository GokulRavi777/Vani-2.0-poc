"""
Idempotent schema migration helper for VANI 2.0 (SQLite & PostgreSQL compatible).

Ensures new tables and additive columns on existing tables (e.g., interview_sessions)
are created safely without destructive migrations.
"""

import logging
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from backend.app.database import Base

logger = logging.getLogger("vani.migrations")

_INTERVIEW_SESSION_ADDITIVE_COLUMNS = [
    ("selected_sub_skill", "VARCHAR(100)"),
    ("updated_at", "TIMESTAMP"),
    ("version", "INTEGER NOT NULL DEFAULT 1"),
    ("current_stage", "VARCHAR(64) NOT NULL DEFAULT 'GREETING'"),
    ("previous_state", "VARCHAR(64)"),
    ("current_question_id", "VARCHAR(128)"),
    ("primary_question_count", "INTEGER NOT NULL DEFAULT 0"),
    ("max_primary_questions", "INTEGER NOT NULL DEFAULT 3"),
    ("follow_up_count_for_current_question", "INTEGER NOT NULL DEFAULT 0"),
    ("max_follow_ups_per_question", "INTEGER NOT NULL DEFAULT 1"),
    ("is_paused", "BOOLEAN NOT NULL DEFAULT 0"),
    ("is_completed", "BOOLEAN NOT NULL DEFAULT 0"),
    ("off_topic_count", "INTEGER NOT NULL DEFAULT 0"),
    ("warning_level", "INTEGER NOT NULL DEFAULT 0"),
    ("readiness_status", "VARCHAR(32) NOT NULL DEFAULT 'PENDING'"),
    ("wait_reason", "VARCHAR(64)"),
    ("wait_started_at", "FLOAT"),
    ("clarification_count", "INTEGER NOT NULL DEFAULT 0"),
    ("question_visit_mode", "VARCHAR(32) NOT NULL DEFAULT 'INITIAL'"),
    ("last_agent_utterance", "TEXT NOT NULL DEFAULT ''"),
    ("revisit_queue_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("skipped_question_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("revisited_question_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("used_flavors_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("concepts_mentioned_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("unclear_or_missing_concepts_json", "TEXT NOT NULL DEFAULT '[]'"),
]


def run_schema_migrations(target_engine: Engine) -> None:
    """Creates missing tables and applies additive column migrations idempotently."""
    # Ensure all ORM models are registered on Base.metadata
    import backend.app.models  # noqa: F401

    Base.metadata.create_all(bind=target_engine)

    inspector = inspect(target_engine)
    if "interview_sessions" not in inspector.get_table_names():
        return

    existing_cols = {col["name"] for col in inspector.get_columns("interview_sessions")}
    dialect = target_engine.dialect.name

    with target_engine.begin() as conn:
        for col_name, col_type in _INTERVIEW_SESSION_ADDITIVE_COLUMNS:
            if col_name not in existing_cols:
                ddl_type = col_type
                if dialect == "postgresql" and "DEFAULT 0" in ddl_type and "BOOLEAN" in ddl_type:
                    ddl_type = ddl_type.replace("DEFAULT 0", "DEFAULT FALSE")
                conn.execute(text(f"ALTER TABLE interview_sessions ADD COLUMN {col_name} {ddl_type}"))
                logger.info("Applied additive migration: interview_sessions.%s", col_name)
