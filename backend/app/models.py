"""
SQLAlchemy ORM models for VANI 2.0 Candidate Portal and Assessment Tracking.
"""

from datetime import datetime
from sqlalchemy import Boolean, Column, String, Integer, Float, DateTime, Text, ForeignKey, UniqueConstraint
from sqlalchemy.orm import relationship
from backend.app.database import Base


class Candidate(Base):
    __tablename__ = "candidates"

    id = Column(String(36), primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    name = Column(String(255), nullable=False)
    password_hash = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    sessions = relationship("InterviewSession", back_populates="candidate")


class InterviewSession(Base):
    __tablename__ = "interview_sessions"

    id = Column(String(36), primary_key=True, index=True)
    candidate_id = Column(String(36), ForeignKey("candidates.id"), nullable=False)
    selected_skill = Column(String(64), default="Python", nullable=False)
    selected_sub_skill = Column(String(100), nullable=True)
    room_name = Column(String(128), unique=True, index=True, nullable=False)
    session_status = Column(String(32), default="CREATED", nullable=False)
    # CREATED, READY, CONNECTING, IN_PROGRESS, COMPLETED, TERMINATED, FAILED

    terminal_outcome = Column(String(64), nullable=True)
    # COMPLETED, TERMINATED_BY_CANDIDATE, TERMINATED_BY_GUARDRAIL, TERMINATED_BY_SYSTEM_ERROR

    termination_reason = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    duration_seconds = Column(Float, default=0.0)

    # Authoritative orchestration & optimistic concurrency state
    version = Column(Integer, default=1, nullable=False)
    current_stage = Column(String(64), default="GREETING", nullable=False)
    previous_state = Column(String(64), nullable=True)
    current_question_id = Column(String(128), nullable=True)
    primary_question_count = Column(Integer, default=0, nullable=False)
    max_primary_questions = Column(Integer, default=3, nullable=False)
    follow_up_count_for_current_question = Column(Integer, default=0, nullable=False)
    max_follow_ups_per_question = Column(Integer, default=1, nullable=False)
    is_paused = Column(Boolean, default=False, nullable=False)
    is_completed = Column(Boolean, default=False, nullable=False)
    off_topic_count = Column(Integer, default=0, nullable=False)
    warning_level = Column(Integer, default=0, nullable=False)
    readiness_status = Column(String(32), default="PENDING", nullable=False)
    wait_reason = Column(String(64), nullable=True)
    wait_started_at = Column(Float, nullable=True)
    clarification_count = Column(Integer, default=0, nullable=False)
    question_visit_mode = Column(String(32), default="INITIAL", nullable=False)
    last_agent_utterance = Column(Text, default="", nullable=False)

    # Bounded JSON collections
    revisit_queue_json = Column(Text, default="[]", nullable=False)
    skipped_question_ids_json = Column(Text, default="[]", nullable=False)
    revisited_question_ids_json = Column(Text, default="[]", nullable=False)
    used_flavors_json = Column(Text, default="[]", nullable=False)
    concepts_mentioned_json = Column(Text, default="[]", nullable=False)
    unclear_or_missing_concepts_json = Column(Text, default="[]", nullable=False)

    # Serialized JSON result fields
    transcript_json = Column(Text, default="[]")
    assessment_summary_json = Column(Text, default="{}")

    candidate = relationship("Candidate", back_populates="sessions")
    questions = relationship(
        "InterviewQuestionRecord",
        back_populates="session",
        cascade="all, delete-orphan",
    )
    answers = relationship(
        "CandidateAnswerRecord",
        back_populates="session",
        cascade="all, delete-orphan",
    )
    operations = relationship(
        "ExternalOperationRecord",
        back_populates="session",
        cascade="all, delete-orphan",
    )
    audit_events = relationship(
        "SessionAuditEvent",
        back_populates="session",
        cascade="all, delete-orphan",
    )


class InterviewQuestionRecord(Base):
    """Normalized question assignment and lifecycle record for an interview session."""

    __tablename__ = "interview_question_records"
    __table_args__ = (
        UniqueConstraint("session_id", "generation_request_id", name="uq_session_gen_req"),
    )

    question_id = Column(String(128), primary_key=True, index=True)
    session_id = Column(
        String(36),
        ForeignKey("interview_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    generation_request_id = Column(String(128), index=True, nullable=True)
    question_type = Column(String(32), default="PRIMARY", nullable=False)  # PRIMARY | FOLLOW_UP | CODING
    flavor = Column(String(32), default="conceptual", nullable=False)
    question_text = Column(Text, nullable=False)
    candidate_payload_json = Column(Text, default="{}", nullable=False)
    server_metadata_json = Column(Text, default="{}", nullable=False)
    topic = Column(String(128), default="", nullable=False)
    difficulty = Column(String(64), default="Intermediate", nullable=False)
    question_order = Column(Integer, default=1, nullable=False)
    visit_mode = Column(String(32), default="INITIAL", nullable=False)
    assignment_status = Column(String(32), default="ASSIGNED", nullable=False)
    delivery_status = Column(String(32), default="DELIVERY_PENDING", nullable=False)
    clarification_count = Column(Integer, default=0, nullable=False)
    revisit_allowed = Column(Boolean, default=True, nullable=False)
    revisit_used = Column(Boolean, default=False, nullable=False)
    revisit_count = Column(Integer, default=0, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    session = relationship("InterviewSession", back_populates="questions")


class CandidateAnswerRecord(Base):
    """Normalized candidate answer record with idempotency key and evaluation result."""

    __tablename__ = "candidate_answer_records"

    answer_id = Column(String(128), primary_key=True, index=True)
    session_id = Column(
        String(36),
        ForeignKey("interview_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    question_id = Column(
        String(128),
        ForeignKey("interview_question_records.question_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    turn_id = Column(String(128), nullable=True)
    idempotency_key = Column(String(128), unique=True, index=True, nullable=True)
    answer_content = Column(Text, nullable=False)
    answer_status = Column(String(32), default="COMMITTED", nullable=False)
    answer_type = Column(String(32), default="VOICE", nullable=False)  # VOICE | STRUCTURED | CODING | FOLLOW_UP
    evaluation_json = Column(Text, default="{}", nullable=False)
    received_at = Column(DateTime, default=datetime.utcnow)
    committed_at = Column(DateTime, default=datetime.utcnow)

    session = relationship("InterviewSession", back_populates="answers")


class ExternalOperationRecord(Base):
    """Durable tracking for non-idempotent external LLM, MCP, LiveKit, and Coding Platform calls."""

    __tablename__ = "external_operation_records"

    operation_id = Column(String(128), primary_key=True, index=True)
    session_id = Column(
        String(36),
        ForeignKey("interview_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    turn_id = Column(String(128), nullable=True)
    operation_type = Column(String(64), nullable=False)
    idempotency_key = Column(String(128), unique=True, index=True, nullable=False)
    status = Column(String(32), default="PENDING", nullable=False)
    # PENDING, IN_PROGRESS, SUCCEEDED, FAILED, UNKNOWN
    request_json = Column(Text, default="{}", nullable=False)
    result_json = Column(Text, default="{}", nullable=False)
    error_info = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)

    session = relationship("InterviewSession", back_populates="operations")


class SessionAuditEvent(Base):
    """Append-only domain audit event table written atomically with session mutations."""

    __tablename__ = "session_audit_events"

    event_id = Column(String(128), primary_key=True, index=True)
    session_id = Column(
        String(36),
        ForeignKey("interview_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    turn_id = Column(String(128), nullable=True)
    event_type = Column(String(64), index=True, nullable=False)
    entity_type = Column(String(64), nullable=False)
    entity_id = Column(String(128), nullable=False)
    aggregate_version = Column(Integer, nullable=False)
    payload_json = Column(Text, default="{}", nullable=False)
    correlation_id = Column(String(128), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    session = relationship("InterviewSession", back_populates="audit_events")


class MotherSkill(Base):
    """Primary table storing top-level interview domains (e.g., Python, Java, SQL)."""

    __tablename__ = "mother_skills"

    id = Column(Integer, primary_key=True, autoincrement=True, index=True)
    name = Column(String(64), unique=True, index=True, nullable=False)
    description = Column(Text, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    sub_skills = relationship(
        "SubSkill",
        back_populates="mother_skill",
        cascade="all, delete-orphan",
    )


class SubSkill(Base):
    """Secondary table storing specialized skills & few-shot prompts under each MotherSkill."""

    __tablename__ = "sub_skills"
    __table_args__ = (
        UniqueConstraint("mother_skill_id", "name", name="uq_mother_sub_skill"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True, index=True)
    mother_skill_id = Column(
        Integer,
        ForeignKey("mother_skills.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name = Column(String(100), index=True, nullable=False)
    description = Column(Text, nullable=False)
    topics_json = Column(Text, default="[]", nullable=False)
    difficulty_levels_json = Column(Text, default='["Beginner", "Intermediate"]', nullable=False)
    system_prompt = Column(Text, nullable=False)
    few_shot_prompt = Column(Text, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    mother_skill = relationship("MotherSkill", back_populates="sub_skills")
