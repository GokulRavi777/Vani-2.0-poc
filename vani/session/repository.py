"""
SQLAlchemy repository for authoritative interview session persistence,
question records, candidate answers, external operations, and audit events.
"""

import json
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from backend.app.models import (
    CandidateAnswerRecord,
    ExternalOperationRecord,
    InterviewQuestionRecord,
    InterviewSession,
    SessionAuditEvent,
)
from vani.session.exceptions import OptimisticConcurrencyError, SessionNotFoundError


def _loads_list(raw: Optional[str]) -> List[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _loads_dict(raw: Optional[str]) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


class SessionRepository:
    """Low-level persistence operations within a caller-managed DB transaction."""

    @staticmethod
    def get_session(db: Session, session_id: str) -> InterviewSession:
        row = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
        if not row:
            raise SessionNotFoundError(f"InterviewSession '{session_id}' not found.")
        return row

    @staticmethod
    def bump_version_or_raise(db: Session, session_id: str, expected_version: int) -> int:
        """Atomically increments version if expected_version matches; raises OptimisticConcurrencyError otherwise."""
        updated = (
            db.query(InterviewSession)
            .filter(
                InterviewSession.id == session_id,
                InterviewSession.version == expected_version,
            )
            .update(
                {
                    InterviewSession.version: expected_version + 1,
                    InterviewSession.updated_at: datetime.utcnow(),
                },
                synchronize_session=False,
            )
        )
        if updated != 1:
            row = db.query(InterviewSession.version).filter(InterviewSession.id == session_id).first()
            if not row:
                raise SessionNotFoundError(f"InterviewSession '{session_id}' not found.")
            raise OptimisticConcurrencyError(
                f"Version conflict on session '{session_id}': expected {expected_version}, actual {row[0]}."
            )
        return expected_version + 1

    @staticmethod
    def append_audit_event(
        db: Session,
        *,
        session_id: str,
        event_type: str,
        entity_type: str,
        entity_id: str,
        aggregate_version: int,
        payload: Optional[Dict[str, Any]] = None,
        turn_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        event_id: Optional[str] = None,
    ) -> SessionAuditEvent:
        ev = SessionAuditEvent(
            event_id=event_id or f"evt_{uuid.uuid4().hex[:16]}",
            session_id=session_id,
            turn_id=turn_id,
            event_type=event_type,
            entity_type=entity_type,
            entity_id=entity_id,
            aggregate_version=aggregate_version,
            payload_json=json.dumps(payload or {}),
            correlation_id=correlation_id,
            created_at=datetime.utcnow(),
        )
        db.add(ev)
        return ev

    @staticmethod
    def get_question(db: Session, question_id: str) -> Optional[InterviewQuestionRecord]:
        return (
            db.query(InterviewQuestionRecord)
            .filter(InterviewQuestionRecord.question_id == question_id)
            .first()
        )

    @staticmethod
    def get_question_by_generation_request(
        db: Session,
        session_id: str,
        generation_request_id: str,
    ) -> Optional[InterviewQuestionRecord]:
        return (
            db.query(InterviewQuestionRecord)
            .filter(
                InterviewQuestionRecord.session_id == session_id,
                InterviewQuestionRecord.generation_request_id == generation_request_id,
            )
            .first()
        )

    @staticmethod
    def list_questions(db: Session, session_id: str) -> List[InterviewQuestionRecord]:
        return (
            db.query(InterviewQuestionRecord)
            .filter(InterviewQuestionRecord.session_id == session_id)
            .order_by(InterviewQuestionRecord.question_order.asc(), InterviewQuestionRecord.created_at.asc())
            .all()
        )

    @staticmethod
    def get_answer_by_idempotency_key(db: Session, idempotency_key: str) -> Optional[CandidateAnswerRecord]:
        return (
            db.query(CandidateAnswerRecord)
            .filter(CandidateAnswerRecord.idempotency_key == idempotency_key)
            .first()
        )

    @staticmethod
    def list_answers(db: Session, session_id: str) -> List[CandidateAnswerRecord]:
        return (
            db.query(CandidateAnswerRecord)
            .filter(CandidateAnswerRecord.session_id == session_id)
            .order_by(CandidateAnswerRecord.received_at.asc())
            .all()
        )

    @staticmethod
    def get_operation_by_idempotency_key(db: Session, idempotency_key: str) -> Optional[ExternalOperationRecord]:
        return (
            db.query(ExternalOperationRecord)
            .filter(ExternalOperationRecord.idempotency_key == idempotency_key)
            .first()
        )

    @staticmethod
    def get_active_operation(db: Session, session_id: str) -> Optional[ExternalOperationRecord]:
        return (
            db.query(ExternalOperationRecord)
            .filter(
                ExternalOperationRecord.session_id == session_id,
                ExternalOperationRecord.status.in_(["PENDING", "IN_PROGRESS", "UNKNOWN"]),
            )
            .order_by(ExternalOperationRecord.created_at.desc())
            .first()
        )
