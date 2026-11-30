"""
SQLAlchemy models for Coding Questions (bank + LLM-generated) and Coding Sessions.
"""

from datetime import datetime, timezone
from sqlalchemy import Column, String, Integer, Float, DateTime, Text, ForeignKey
from sqlalchemy.orm import relationship
from coding_platform.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CodingQuestion(Base):
    __tablename__ = "coding_questions"

    id = Column(String, primary_key=True, index=True)
    skill = Column(String, nullable=False, default="Python", index=True)
    sub_skill = Column(String, nullable=True, index=True)
    difficulty = Column(String, nullable=False, default="medium")
    title = Column(String, nullable=False)
    problem_statement = Column(Text, nullable=False)
    language = Column(String, nullable=False, default="python")
    function_name = Column(String, nullable=False)
    starter_code = Column(Text, nullable=False)
    sample_tests_json = Column(Text, nullable=False)  # Visible test cases
    hidden_tests_json = Column(Text, nullable=False)  # Hidden grading test cases
    time_limit_seconds = Column(Float, nullable=False, default=5.0)
    memory_limit_mb = Column(Integer, nullable=False, default=128)
    source = Column(String, nullable=False, default="bank")  # "bank" | "llm_generated"
    created_at = Column(DateTime(timezone=True), default=_utcnow)

    sessions = relationship("CodingSession", back_populates="question")


class CodingSession(Base):
    __tablename__ = "coding_sessions"

    challenge_token = Column(String, primary_key=True, index=True)
    vani_session_id = Column(String, nullable=False, index=True)
    candidate_id = Column(String, nullable=False, default="candidate")
    question_id = Column(String, ForeignKey("coding_questions.id"), nullable=False)
    status = Column(String, nullable=False, default="ACTIVE")  # ACTIVE | SUBMITTED | EXPIRED
    submitted_code = Column(Text, nullable=True)
    sample_passed = Column(Integer, nullable=False, default=0)
    hidden_passed = Column(Integer, nullable=False, default=0)
    total_tests = Column(Integer, nullable=False, default=0)
    runtime_ms = Column(Float, nullable=False, default=0.0)
    evaluation_json = Column(Text, nullable=True)
    proctoring_events_json = Column(Text, nullable=False, default="[]")
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), default=_utcnow)
    submitted_at = Column(DateTime(timezone=True), nullable=True)

    question = relationship("CodingQuestion", back_populates="sessions")
