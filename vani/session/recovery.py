"""
Domain-Based Recovery & Operation Reconciliation for VANI 2.0.

PostgreSQL/SQLite domain state via SessionService is authoritative.
LangGraph checkpoints are validated against authoritative session version
and rejected if stale or inconsistent.
"""

import logging
from typing import Any, Dict, Optional

from vani.graph.state import InterviewState
from vani.session.schemas import ExternalOperationDTO, SessionSnapshot
from vani.session.service import SessionService, session_service

logger = logging.getLogger("vani.session.recovery")


class RecoveryCoordinator:
    """Reconstructs orchestration state from authoritative DB state and reconciles incomplete ops."""

    def __init__(self, sess_service: Optional[SessionService] = None) -> None:
        self._session_service = sess_service or session_service

    def validate_checkpoint(
        self,
        snapshot: SessionSnapshot,
        checkpoint_state: Optional[Dict[str, Any]],
    ) -> bool:
        """Returns True only if checkpoint version matches authoritative DB version."""
        if not checkpoint_state:
            return False
        if snapshot.is_terminal:
            return False
        cp_version = checkpoint_state.get("state_version")
        if cp_version is None or int(cp_version) != int(snapshot.version):
            logger.warning(
                "Rejecting stale LangGraph checkpoint for session %s (checkpoint_ver=%s, db_ver=%s).",
                snapshot.session_id,
                cp_version,
                snapshot.version,
            )
            return False
        return True

    def reconcile_active_operation(
        self,
        snapshot: SessionSnapshot,
        active_op: Optional[ExternalOperationDTO],
    ) -> Dict[str, Any]:
        """Determines safe recovery action without duplicating completed external operations."""
        if snapshot.is_terminal:
            return {"action": "TERMINAL", "resume_node": None}

        # Case 1: Question was already assigned in DB, but delivery was interrupted
        if snapshot.active_question and snapshot.active_question.delivery_status in ("DELIVERY_PENDING", "DELIVERY_FAILED"):
            return {
                "action": "RETRY_DELIVERY",
                "resume_node": "question_delivery",
                "question_id": snapshot.active_question.question_id,
            }

        # Case 2: External generation operation exists in IN_PROGRESS / UNKNOWN state
        if active_op and active_op.status in ("IN_PROGRESS", "UNKNOWN", "PENDING"):
            logger.warning(
                "Reconciling incomplete operation %s (type=%s, status=%s) for session %s.",
                active_op.operation_id,
                active_op.operation_type,
                active_op.status,
                snapshot.session_id,
            )
            # Mark UNKNOWN so blind retry is avoided unless explicitly safe
            if active_op.status == "IN_PROGRESS":
                self._session_service.update_operation_status(
                    active_op.idempotency_key,
                    status="UNKNOWN",
                    error_info="Process interrupted during external operation.",
                )
            return {
                "action": "RECONCILE_OPERATION",
                "operation_id": active_op.operation_id,
                "operation_type": active_op.operation_type,
                "idempotency_key": active_op.idempotency_key,
            }

        return {"action": "NORMAL_TURN", "resume_node": None}

    def reconstruct_interview_state(
        self,
        snapshot: SessionSnapshot,
        *,
        turn_id: str,
        correlation_id: str,
        candidate_utterance: str = "",
        input_type: str = "VOICE",
    ) -> InterviewState:
        """Builds a fresh, bounded InterviewState purely from authoritative SessionSnapshot."""
        active_q = snapshot.active_question
        return {
            "session_id": snapshot.session_id,
            "turn_id": turn_id,
            "correlation_id": correlation_id,
            "state_version": snapshot.version,
            "candidate_utterance": candidate_utterance,
            "input_type": input_type,  # type: ignore[typeddict-item]
            "is_correction": False,
            "snapshot": snapshot.model_dump(),
            "selected_skill": snapshot.selected_skill,
            "selected_sub_skill": snapshot.selected_sub_skill,
            "current_question_id": snapshot.current_question_id,
            "current_question_text": active_q.question_text if active_q else None,
            "current_question_topic": active_q.topic if active_q else None,
            "current_expected_concepts": (active_q.server_metadata.get("expected_concepts", []) if active_q else []),
            "primary_question_count": snapshot.primary_question_count,
            "max_primary_questions": snapshot.max_primary_questions,
            "follow_up_count_for_current_question": snapshot.follow_up_count_for_current_question,
            "max_follow_ups_per_question": snapshot.max_follow_ups_per_question,
            "question_visit_mode": snapshot.question_visit_mode,  # type: ignore[typeddict-item]
            "current_state": snapshot.current_stage,
            "is_paused": snapshot.is_paused,
            "is_completed": snapshot.is_completed,
            "termination_reason": snapshot.termination_reason,
            "terminal_outcome": snapshot.terminal_outcome,
            "stage_1_route": None,
            "stage_2_route": None,
            "next_action": None,
            "current_action": None,
            "generation_request_id": None,
            "ack_text": None,
            "current_service_result": None,
            "agent_response": "",
            "question_payload": active_q.candidate_payload if active_q else None,
            "retryable": False,
        }


recovery_coordinator = RecoveryCoordinator()
