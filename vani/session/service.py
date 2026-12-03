"""
Authoritative Session Service for VANI 2.0.

Owns all persisted interview session mutations, optimistic concurrency control,
atomic audit event logging, question lifecycle transitions, answer commitment,
and external operation tracking.
"""

import asyncio
import json
import logging
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.app.database import SessionLocal
from backend.app.models import (
    CandidateAnswerRecord,
    ExternalOperationRecord,
    InterviewQuestionRecord,
    InterviewSession,
)
from vani.session.exceptions import SessionNotFoundError, SessionValidationError
from vani.session.operations import validate_question_transition
from vani.session.repository import SessionRepository, _loads_dict, _loads_list
from vani.session.schemas import (
    CandidateAnswerDTO,
    ExternalOperationDTO,
    OperationStatus,
    QuestionRecordDTO,
    SessionSnapshot,
)

logger = logging.getLogger("vani.session.service")


def _to_question_dto(row: InterviewQuestionRecord) -> QuestionRecordDTO:
    return QuestionRecordDTO(
        question_id=row.question_id,
        session_id=row.session_id,
        generation_request_id=row.generation_request_id,
        question_type=row.question_type,  # type: ignore[arg-type]
        flavor=row.flavor,
        question_text=row.question_text,
        candidate_payload=_loads_dict(row.candidate_payload_json),
        server_metadata=_loads_dict(row.server_metadata_json),
        topic=row.topic,
        difficulty=row.difficulty,
        question_order=row.question_order,
        visit_mode=row.visit_mode,
        assignment_status=row.assignment_status,
        delivery_status=row.delivery_status,
        clarification_count=row.clarification_count,
        revisit_allowed=row.revisit_allowed,
        revisit_used=row.revisit_used,
        revisit_count=row.revisit_count,
    )


def _to_operation_dto(row: ExternalOperationRecord) -> ExternalOperationDTO:
    return ExternalOperationDTO(
        operation_id=row.operation_id,
        session_id=row.session_id,
        turn_id=row.turn_id,
        operation_type=row.operation_type,
        idempotency_key=row.idempotency_key,
        status=row.status,  # type: ignore[arg-type]
        request_data=_loads_dict(row.request_json),
        result_data=_loads_dict(row.result_json),
        error_info=row.error_info,
    )


def _build_snapshot(db: Session, row: InterviewSession) -> SessionSnapshot:
    questions = SessionRepository.list_questions(db, row.id)
    active_q = None
    if row.current_question_id:
        for q in questions:
            if q.question_id == row.current_question_id:
                active_q = _to_question_dto(q)
                break

    mother_skill = row.selected_skill
    sub_skill = row.selected_sub_skill
    if "::" in mother_skill and not sub_skill:
        m_part, s_part = mother_skill.split("::", 1)
        mother_skill = m_part.strip()
        sub_skill = s_part.strip() or None

    return SessionSnapshot(
        session_id=row.id,
        candidate_id=row.candidate_id,
        room_name=row.room_name,
        selected_skill=mother_skill,
        selected_sub_skill=sub_skill,
        session_status=row.session_status,
        terminal_outcome=row.terminal_outcome,
        termination_reason=row.termination_reason,
        version=row.version,
        current_stage=row.current_stage,
        previous_state=row.previous_state,
        current_question_id=row.current_question_id,
        primary_question_count=row.primary_question_count,
        max_primary_questions=row.max_primary_questions,
        follow_up_count_for_current_question=row.follow_up_count_for_current_question,
        max_follow_ups_per_question=row.max_follow_ups_per_question,
        is_paused=row.is_paused,
        is_completed=row.is_completed,
        off_topic_count=row.off_topic_count,
        warning_level=row.warning_level,
        readiness_status=row.readiness_status,
        wait_reason=row.wait_reason,
        wait_started_at=row.wait_started_at,
        clarification_count=row.clarification_count,
        question_visit_mode=row.question_visit_mode,
        last_agent_utterance=row.last_agent_utterance or "",
        revisit_queue=_loads_list(row.revisit_queue_json),
        skipped_question_ids=_loads_list(row.skipped_question_ids_json),
        revisited_question_ids=_loads_list(row.revisited_question_ids_json),
        used_flavors=_loads_list(row.used_flavors_json),
        concepts_mentioned=_loads_list(row.concepts_mentioned_json),
        unclear_or_missing_concepts=_loads_list(row.unclear_or_missing_concepts_json),
        presented_question_ids=[q.question_id for q in questions if q.question_type in ("PRIMARY", "CODING")],
        active_question=active_q,
        is_terminal=row.session_status in ("COMPLETED", "TERMINATED", "CLOSED", "FAILED"),
    )


class SessionService:
    """Application service owning all authoritative interview session state & transactions."""

    def __init__(self, session_factory: Callable[[], Session] = SessionLocal) -> None:
        self._session_factory = session_factory

    def _run_tx(self, fn: Callable[[Session], Any]) -> Any:
        db = self._session_factory()
        try:
            res = fn(db)
            db.commit()
            return res
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def get_session_snapshot(self, session_id: str) -> SessionSnapshot:
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            return _build_snapshot(db, row)

        db = self._session_factory()
        try:
            return _op(db)
        finally:
            db.close()

    def ensure_session_exists(
        self,
        session_id: str,
        *,
        selected_skill: str = "Python",
        selected_sub_skill: Optional[str] = None,
    ) -> SessionSnapshot:
        """Ensures an InterviewSession row exists in DB (used by CLI/unit-test sessions)."""
        from backend.app.models import Candidate

        def _op(db: Session) -> SessionSnapshot:
            existing = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
            if existing:
                return _build_snapshot(db, existing)

            cand = db.query(Candidate).filter(Candidate.email == "candidate@vani.ai").first()
            if not cand:
                from sqlalchemy.exc import IntegrityError
                try:
                    with db.begin_nested():
                        cand = Candidate(
                            id=f"cand_{uuid.uuid4().hex[:12]}",
                            email="candidate@vani.ai",
                            name="Demo Candidate",
                            password_hash="demo",
                        )
                        db.add(cand)
                        db.flush()
                except IntegrityError:
                    cand = db.query(Candidate).filter(Candidate.email == "candidate@vani.ai").first()

            row = InterviewSession(
                id=session_id,
                candidate_id=cand.id,
                selected_skill=selected_skill or "Python",
                selected_sub_skill=selected_sub_skill,
                room_name=session_id,
                session_status="IN_PROGRESS",
                started_at=datetime.utcnow(),
            )
            db.add(row)
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def start_session(self, session_id: str, *, correlation_id: Optional[str] = None) -> SessionSnapshot:
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            if row.session_status in ("COMPLETED", "TERMINATED", "FAILED"):
                raise SessionValidationError(f"Cannot start terminal session '{session_id}'.")
            new_ver = SessionRepository.bump_version_or_raise(db, session_id, row.version)
            row.session_status = "CONNECTING"
            if not row.started_at:
                row.started_at = datetime.utcnow()
            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                event_type="SESSION_CONNECTING",
                entity_type="InterviewSession",
                entity_id=session_id,
                aggregate_version=new_ver,
                payload={"session_status": "CONNECTING"},
                correlation_id=correlation_id,
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def mark_session_in_progress(self, session_id: str, *, correlation_id: Optional[str] = None) -> SessionSnapshot:
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            if row.session_status in ("CREATED", "CONNECTING"):
                new_ver = SessionRepository.bump_version_or_raise(db, session_id, row.version)
                row.session_status = "IN_PROGRESS"
                if not row.started_at:
                    row.started_at = datetime.utcnow()
                SessionRepository.append_audit_event(
                    db,
                    session_id=session_id,
                    event_type="SESSION_IN_PROGRESS",
                    entity_type="InterviewSession",
                    entity_id=session_id,
                    aggregate_version=new_ver,
                    payload={"session_status": "IN_PROGRESS"},
                    correlation_id=correlation_id,
                )
                db.flush()
                db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def mark_session_dispatch_failed(
        self,
        session_id: str,
        error: str,
        *,
        correlation_id: Optional[str] = None,
    ) -> SessionSnapshot:
        """Compensating transition so failed LiveKit dispatch never leaves a session stuck in CONNECTING."""
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            if row.session_status == "CONNECTING":
                new_ver = SessionRepository.bump_version_or_raise(db, session_id, row.version)
                row.session_status = "FAILED"
                row.terminal_outcome = "TERMINATED_BY_SYSTEM_ERROR"
                row.termination_reason = f"DISPATCH_FAILED: {error[:180]}"
                row.completed_at = datetime.utcnow()
                SessionRepository.append_audit_event(
                    db,
                    session_id=session_id,
                    event_type="SESSION_DISPATCH_FAILED",
                    entity_type="InterviewSession",
                    entity_id=session_id,
                    aggregate_version=new_ver,
                    payload={"error": error[:300]},
                    correlation_id=correlation_id,
                )
                db.flush()
                db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def increment_question_clarification(
        self,
        session_id: str,
        question_id: str,
        expected_version: int,
        *,
        turn_id: Optional[str] = None,
    ) -> SessionSnapshot:
        """Atomically increments per-question clarification_count (enforcing max 1)."""
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            q_rec = SessionRepository.get_question(db, question_id)
            if not q_rec or q_rec.session_id != session_id:
                raise SessionNotFoundError(f"Question '{question_id}' not found in session '{session_id}'.")
            if q_rec.clarification_count >= 1:
                raise SessionValidationError("Question clarification allowance already used.")
            new_ver = SessionRepository.bump_version_or_raise(db, session_id, expected_version)
            q_rec.clarification_count += 1
            q_rec.updated_at = datetime.utcnow()
            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                turn_id=turn_id,
                event_type="QUESTION_CLARIFICATION",
                entity_type="InterviewQuestionRecord",
                entity_id=question_id,
                aggregate_version=new_ver,
                payload={"clarification_count": q_rec.clarification_count},
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def mark_question_timed_out(
        self,
        session_id: str,
        question_id: str,
        expected_version: int,
        *,
        turn_id: Optional[str] = None,
    ) -> SessionSnapshot:
        """Atomically marks an active question as TIMED_OUT."""
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            q_rec = SessionRepository.get_question(db, question_id)
            if not q_rec or q_rec.session_id != session_id:
                return _build_snapshot(db, row)
            new_ver = SessionRepository.bump_version_or_raise(db, session_id, expected_version)
            q_rec.delivery_status = "TIMED_OUT"
            q_rec.updated_at = datetime.utcnow()
            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                turn_id=turn_id,
                event_type="QUESTION_TIMED_OUT",
                entity_type="InterviewQuestionRecord",
                entity_id=question_id,
                aggregate_version=new_ver,
                payload={"question_id": question_id},
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def update_stage_state(
        self,
        session_id: str,
        *,
        expected_version: int,
        current_stage: str,
        last_agent_utterance: Optional[str] = None,
        readiness_status: Optional[str] = None,
        wait_reason: Optional[str] = None,
        wait_started_at: Optional[float] = None,
        clarification_count: Optional[int] = None,
        turn_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> SessionSnapshot:
        """Atomically updates Stage 1/2 conversational orchestration fields."""
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            new_ver = SessionRepository.bump_version_or_raise(db, session_id, expected_version)
            row.current_stage = current_stage
            if last_agent_utterance is not None:
                row.last_agent_utterance = last_agent_utterance
            if readiness_status is not None:
                row.readiness_status = readiness_status
            if wait_reason is not None:
                row.wait_reason = wait_reason
            if wait_started_at is not None:
                row.wait_started_at = wait_started_at
            if clarification_count is not None:
                row.clarification_count = clarification_count
            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                turn_id=turn_id,
                event_type="STAGE_TRANSITION",
                entity_type="InterviewSession",
                entity_id=session_id,
                aggregate_version=new_ver,
                payload={"current_stage": current_stage, "readiness_status": row.readiness_status},
                correlation_id=correlation_id,
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def assign_question(
        self,
        session_id: str,
        question: Dict[str, Any],
        expected_version: int,
        idempotency_key: str,
        *,
        turn_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> SessionSnapshot:
        """Idempotently assigns a generated question to the session and increments counters atomically."""
        def _op(db: Session) -> SessionSnapshot:
            existing_q = SessionRepository.get_question_by_generation_request(db, session_id, idempotency_key)
            if existing_q:
                row = SessionRepository.get_session(db, session_id)
                return _build_snapshot(db, row)

            row = SessionRepository.get_session(db, session_id)
            if row.is_paused:
                raise SessionValidationError("Cannot assign a question while session is paused.")
            if row.session_status in ("COMPLETED", "TERMINATED", "CLOSED", "FAILED") or row.is_completed:
                raise SessionValidationError("Cannot assign a question to a terminal session.")

            q_type = str(question.get("question_type") or "PRIMARY").upper()
            if q_type in ("PRIMARY", "CODING") and row.primary_question_count >= row.max_primary_questions:
                raise SessionValidationError("Primary question limit reached.")

            new_ver = SessionRepository.bump_version_or_raise(db, session_id, expected_version)
            q_id = str(question["question_id"])
            flavor = str(question.get("flavor") or ("practical_coding" if q_type == "CODING" else "conceptual"))

            if q_type in ("PRIMARY", "CODING"):
                row.primary_question_count += 1
                row.follow_up_count_for_current_question = 0
                used_flavors = _loads_list(row.used_flavors_json)
                used_flavors.append(flavor)
                row.used_flavors_json = json.dumps(used_flavors)

            row.current_question_id = q_id
            row.current_stage = "LISTENING"
            row.question_visit_mode = str(question.get("visit_mode") or "INITIAL")

            q_record = InterviewQuestionRecord(
                question_id=q_id,
                session_id=session_id,
                generation_request_id=idempotency_key,
                question_type=q_type,
                flavor=flavor,
                question_text=str(question.get("question_text") or ""),
                candidate_payload_json=json.dumps(question.get("candidate_payload") or {}),
                server_metadata_json=json.dumps(question.get("server_metadata") or {}),
                topic=str(question.get("topic") or ""),
                difficulty=str(question.get("difficulty") or "Intermediate"),
                question_order=row.primary_question_count,
                visit_mode=row.question_visit_mode,
                assignment_status="ASSIGNED",
                delivery_status="DELIVERY_PENDING",
            )
            db.add(q_record)
            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                turn_id=turn_id,
                event_type="QUESTION_ASSIGNED",
                entity_type="InterviewQuestionRecord",
                entity_id=q_id,
                aggregate_version=new_ver,
                payload={
                    "question_type": q_type,
                    "flavor": flavor,
                    "topic": q_record.topic,
                    "question_order": q_record.question_order,
                    "generation_request_id": idempotency_key,
                },
                correlation_id=correlation_id,
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def record_question_delivery(
        self,
        session_id: str,
        question_id: str,
        status: str,
        expected_version: int,
        *,
        spoken_text: Optional[str] = None,
        turn_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> SessionSnapshot:
        """Records question delivery status (DELIVERED / DELIVERY_FAILED) atomically."""
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            q_rec = SessionRepository.get_question(db, question_id)
            if not q_rec or q_rec.session_id != session_id:
                raise SessionNotFoundError(f"Question '{question_id}' not found in session '{session_id}'.")

            validate_question_transition(q_rec.delivery_status, status)
            new_ver = SessionRepository.bump_version_or_raise(db, session_id, expected_version)
            q_rec.delivery_status = status
            q_rec.updated_at = datetime.utcnow()
            if spoken_text is not None:
                row.last_agent_utterance = spoken_text
            if status == "DELIVERED":
                row.current_stage = "LISTENING"

            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                turn_id=turn_id,
                event_type=f"QUESTION_{status}",
                entity_type="InterviewQuestionRecord",
                entity_id=question_id,
                aggregate_version=new_ver,
                payload={"delivery_status": status},
                correlation_id=correlation_id,
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def begin_answer_capture(
        self,
        session_id: str,
        question_id: str,
        turn_id: str,
        *,
        correlation_id: Optional[str] = None,
    ) -> SessionSnapshot:
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            new_ver = SessionRepository.bump_version_or_raise(db, session_id, row.version)
            row.current_stage = "ANSWER_PROCESSING"
            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                turn_id=turn_id,
                event_type="ANSWER_CAPTURE_STARTED",
                entity_type="InterviewQuestionRecord",
                entity_id=question_id,
                aggregate_version=new_ver,
                payload={"turn_id": turn_id},
                correlation_id=correlation_id,
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def commit_candidate_answer(
        self,
        session_id: str,
        question_id: str,
        answer: Dict[str, Any],
        expected_version: int,
        idempotency_key: str,
        *,
        turn_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> SessionSnapshot:
        """Idempotently commits a candidate answer and evaluation result atomically."""
        def _op(db: Session) -> SessionSnapshot:
            existing_ans = SessionRepository.get_answer_by_idempotency_key(db, idempotency_key)
            if existing_ans:
                row = SessionRepository.get_session(db, session_id)
                return _build_snapshot(db, row)

            row = SessionRepository.get_session(db, session_id)
            q_rec = SessionRepository.get_question(db, question_id)
            if not q_rec or q_rec.session_id != session_id:
                raise SessionNotFoundError(f"Question '{question_id}' not found in session '{session_id}'.")

            new_ver = SessionRepository.bump_version_or_raise(db, session_id, expected_version)
            q_rec.delivery_status = "ANSWERED"
            q_rec.updated_at = datetime.utcnow()

            concepts_identified = list(answer.get("concepts_identified") or [])
            missing_concepts = list(answer.get("missing_concepts") or [])
            existing_concepts = _loads_list(row.concepts_mentioned_json)
            for c in concepts_identified:
                if c not in existing_concepts:
                    existing_concepts.append(c)
            row.concepts_mentioned_json = json.dumps(existing_concepts)
            row.unclear_or_missing_concepts_json = json.dumps(
                [c for c in missing_concepts if c not in existing_concepts]
            )

            # Clear revisit mode if this was a revisited question
            if row.question_visit_mode == "REVISIT":
                revisited = _loads_list(row.revisited_question_ids_json)
                if question_id not in revisited:
                    revisited.append(question_id)
                row.revisited_question_ids_json = json.dumps(revisited)
                row.question_visit_mode = "INITIAL"

            ans_rec = CandidateAnswerRecord(
                answer_id=f"ans_{uuid.uuid4().hex[:14]}",
                session_id=session_id,
                question_id=question_id,
                turn_id=turn_id,
                idempotency_key=idempotency_key,
                answer_content=str(answer.get("answer_text") or ""),
                answer_status=str(answer.get("answer_status") or "COMMITTED"),
                answer_type=str(answer.get("answer_type") or "VOICE"),
                evaluation_json=json.dumps(answer.get("evaluation") or {
                    "concepts_identified": concepts_identified,
                    "missing_concepts": missing_concepts,
                }),
                received_at=datetime.utcnow(),
                committed_at=datetime.utcnow(),
            )
            db.add(ans_rec)
            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                turn_id=turn_id,
                event_type="ANSWER_COMMITTED",
                entity_type="CandidateAnswerRecord",
                entity_id=ans_rec.answer_id,
                aggregate_version=new_ver,
                payload={"question_id": question_id, "answer_type": ans_rec.answer_type},
                correlation_id=correlation_id,
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def record_follow_up(
        self,
        session_id: str,
        question_id: str,
        follow_up: Dict[str, Any],
        expected_version: int,
        *,
        turn_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> SessionSnapshot:
        """Records a follow-up prompt without incrementing primary_question_count."""
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            if row.question_visit_mode == "REVISIT":
                raise SessionValidationError("Follow-ups are not allowed during REVISIT mode.")
            if row.follow_up_count_for_current_question >= row.max_follow_ups_per_question:
                raise SessionValidationError("Follow-up allowance exhausted for current question.")

            new_ver = SessionRepository.bump_version_or_raise(db, session_id, expected_version)
            row.follow_up_count_for_current_question += 1
            row.current_stage = "LISTENING"
            spoken = str(follow_up.get("full_spoken_utterance") or follow_up.get("question_text") or "")
            if spoken:
                row.last_agent_utterance = spoken

            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                turn_id=turn_id,
                event_type="FOLLOW_UP_RECORDED",
                entity_type="InterviewQuestionRecord",
                entity_id=question_id,
                aggregate_version=new_ver,
                payload={
                    "follow_up_count": row.follow_up_count_for_current_question,
                    "question_text": str(follow_up.get("question_text") or ""),
                },
                correlation_id=correlation_id,
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def record_skip_or_revisit(
        self,
        session_id: str,
        question_id: str,
        decision: str,
        expected_version: int,
        *,
        turn_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> SessionSnapshot:
        """Records SKIP_ENTIRELY, REVISIT_AFTER_NEXT, or POP_REVISIT atomically."""
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            q_rec = SessionRepository.get_question(db, question_id) if question_id else None
            new_ver = SessionRepository.bump_version_or_raise(db, session_id, expected_version)

            revisit_queue = _loads_list(row.revisit_queue_json)
            skipped_ids = _loads_list(row.skipped_question_ids_json)

            if decision == "SKIP_ENTIRELY":
                if question_id and question_id not in skipped_ids:
                    skipped_ids.append(question_id)
                revisit_queue = [q for q in revisit_queue if q.get("id") != question_id]
                if q_rec:
                    q_rec.delivery_status = "SKIPPED"
                    q_rec.revisit_allowed = False
                row.skipped_question_ids_json = json.dumps(skipped_ids)
                row.revisit_queue_json = json.dumps(revisit_queue)

            elif decision == "REVISIT_AFTER_NEXT":
                if q_rec and (q_rec.revisit_used or not q_rec.revisit_allowed):
                    raise SessionValidationError(f"Question '{question_id}' cannot be revisited again.")
                if q_rec and not any(q.get("id") == question_id for q in revisit_queue):
                    revisit_queue.append({
                        "id": question_id,
                        "question_text": q_rec.question_text,
                        "topic": q_rec.topic,
                        "flavor": q_rec.flavor,
                    })
                    q_rec.delivery_status = "SKIPPED"
                row.revisit_queue_json = json.dumps(revisit_queue)

            elif decision == "POP_REVISIT":
                if not revisit_queue:
                    raise SessionValidationError("Revisit queue is empty.")
                item = revisit_queue.pop(0)
                popped_id = item["id"]
                popped_q = SessionRepository.get_question(db, popped_id)
                if popped_q:
                    popped_q.revisit_used = True
                    popped_q.revisit_count += 1
                    popped_q.revisit_allowed = False
                    popped_q.visit_mode = "REVISIT"
                    popped_q.delivery_status = "DELIVERED"
                row.revisit_queue_json = json.dumps(revisit_queue)
                row.current_question_id = popped_id
                row.question_visit_mode = "REVISIT"
                row.follow_up_count_for_current_question = 0
                row.current_stage = "LISTENING"

            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                turn_id=turn_id,
                event_type=f"QUESTION_{decision}",
                entity_type="InterviewSession",
                entity_id=question_id or session_id,
                aggregate_version=new_ver,
                payload={"decision": decision},
                correlation_id=correlation_id,
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def pause_session(
        self,
        session_id: str,
        expected_version: int,
        *,
        turn_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> SessionSnapshot:
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            new_ver = SessionRepository.bump_version_or_raise(db, session_id, expected_version)
            if not row.is_paused:
                row.previous_state = row.current_stage
            row.is_paused = True
            row.current_stage = "PAUSED"
            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                turn_id=turn_id,
                event_type="SESSION_PAUSED",
                entity_type="InterviewSession",
                entity_id=session_id,
                aggregate_version=new_ver,
                payload={"previous_state": row.previous_state},
                correlation_id=correlation_id,
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def resume_session(
        self,
        session_id: str,
        expected_version: int,
        *,
        turn_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> SessionSnapshot:
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            new_ver = SessionRepository.bump_version_or_raise(db, session_id, expected_version)
            row.is_paused = False
            row.current_stage = row.previous_state or "LISTENING"
            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                turn_id=turn_id,
                event_type="SESSION_RESUMED",
                entity_type="InterviewSession",
                entity_id=session_id,
                aggregate_version=new_ver,
                payload={"restored_stage": row.current_stage},
                correlation_id=correlation_id,
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def record_off_topic_violation(
        self,
        session_id: str,
        expected_version: int,
        *,
        turn_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> SessionSnapshot:
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            new_ver = SessionRepository.bump_version_or_raise(db, session_id, expected_version)
            row.off_topic_count += 1
            row.warning_level = min(3, row.off_topic_count)
            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                turn_id=turn_id,
                event_type="OFF_TOPIC_VIOLATION",
                entity_type="InterviewSession",
                entity_id=session_id,
                aggregate_version=new_ver,
                payload={"off_topic_count": row.off_topic_count, "warning_level": row.warning_level},
                correlation_id=correlation_id,
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    def finalize_session(
        self,
        session_id: str,
        expected_version: int,
        *,
        terminal_outcome: str = "COMPLETED",
        termination_reason: Optional[str] = None,
        transcript_payload: Optional[Dict[str, Any]] = None,
        assessment_summary: Optional[Dict[str, Any]] = None,
        turn_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> SessionSnapshot:
        """Idempotently finalizes session outcome, transcript, and assessment summary."""
        def _op(db: Session) -> SessionSnapshot:
            row = SessionRepository.get_session(db, session_id)
            if row.session_status in ("COMPLETED", "TERMINATED", "CLOSED") and row.is_completed:
                return _build_snapshot(db, row)

            new_ver = SessionRepository.bump_version_or_raise(db, session_id, expected_version)
            is_term = terminal_outcome != "COMPLETED"
            row.session_status = "TERMINATED" if is_term else "COMPLETED"
            row.terminal_outcome = terminal_outcome
            row.termination_reason = termination_reason
            row.is_completed = True
            row.current_stage = "TERMINATED" if is_term else "COMPLETED"
            row.completed_at = row.completed_at or datetime.utcnow()
            if row.started_at and row.completed_at:
                row.duration_seconds = round((row.completed_at - row.started_at).total_seconds(), 2)
            if transcript_payload is not None:
                row.transcript_json = json.dumps(transcript_payload)
            if assessment_summary is not None:
                row.assessment_summary_json = json.dumps(assessment_summary)

            SessionRepository.append_audit_event(
                db,
                session_id=session_id,
                turn_id=turn_id,
                event_type="SESSION_FINALIZED",
                entity_type="InterviewSession",
                entity_id=session_id,
                aggregate_version=new_ver,
                payload={"terminal_outcome": terminal_outcome, "termination_reason": termination_reason},
                correlation_id=correlation_id,
            )
            db.flush()
            db.refresh(row)
            return _build_snapshot(db, row)

        return self._run_tx(_op)

    # ------------------------------------------------------------------
    # External Operation Durable Tracking
    # ------------------------------------------------------------------

    def get_active_operation(self, session_id: str) -> Optional[ExternalOperationDTO]:
        db = self._session_factory()
        try:
            op = SessionRepository.get_active_operation(db, session_id)
            return _to_operation_dto(op) if op else None
        finally:
            db.close()

    def create_or_get_operation(
        self,
        *,
        session_id: str,
        operation_type: str,
        idempotency_key: str,
        request_data: Optional[Dict[str, Any]] = None,
        turn_id: Optional[str] = None,
    ) -> ExternalOperationDTO:
        def _op(db: Session) -> ExternalOperationDTO:
            existing = SessionRepository.get_operation_by_idempotency_key(db, idempotency_key)
            if existing:
                return _to_operation_dto(existing)

            rec = ExternalOperationRecord(
                operation_id=f"op_{uuid.uuid4().hex[:14]}",
                session_id=session_id,
                turn_id=turn_id,
                operation_type=operation_type,
                idempotency_key=idempotency_key,
                status="IN_PROGRESS",
                request_json=json.dumps(request_data or {}),
                result_json="{}",
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )
            db.add(rec)
            db.flush()
            db.refresh(rec)
            return _to_operation_dto(rec)

        return self._run_tx(_op)

    def update_operation_status(
        self,
        idempotency_key: str,
        *,
        status: OperationStatus,
        result_data: Optional[Dict[str, Any]] = None,
        error_info: Optional[str] = None,
    ) -> Optional[ExternalOperationDTO]:
        def _op(db: Session) -> Optional[ExternalOperationDTO]:
            rec = SessionRepository.get_operation_by_idempotency_key(db, idempotency_key)
            if not rec:
                return None
            rec.status = status
            if result_data is not None:
                rec.result_json = json.dumps(result_data)
            if error_info is not None:
                rec.error_info = error_info
            rec.updated_at = datetime.utcnow()
            if status in ("SUCCEEDED", "FAILED"):
                rec.completed_at = datetime.utcnow()
            db.flush()
            db.refresh(rec)
            return _to_operation_dto(rec)

        return self._run_tx(_op)

    # ------------------------------------------------------------------
    # Async Non-Blocking Wrappers (for LangGraph & LiveKit async paths)
    # ------------------------------------------------------------------

    async def aget_session_snapshot(self, session_id: str) -> SessionSnapshot:
        return await asyncio.to_thread(self.get_session_snapshot, session_id)

    async def aassign_question(self, *args: Any, **kwargs: Any) -> SessionSnapshot:
        return await asyncio.to_thread(self.assign_question, *args, **kwargs)

    async def arecord_question_delivery(self, *args: Any, **kwargs: Any) -> SessionSnapshot:
        return await asyncio.to_thread(self.record_question_delivery, *args, **kwargs)

    async def acommit_candidate_answer(self, *args: Any, **kwargs: Any) -> SessionSnapshot:
        return await asyncio.to_thread(self.commit_candidate_answer, *args, **kwargs)

    async def afinalize_session(self, *args: Any, **kwargs: Any) -> SessionSnapshot:
        return await asyncio.to_thread(self.finalize_session, *args, **kwargs)


session_service = SessionService()
