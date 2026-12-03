"""
Authoritative LangGraph Orchestration Workflow for VANI 2.0.

All node-to-node transitions execute through compiled graph edges.
PostgreSQL/SQLite via SessionService is the authoritative domain state;
MemorySaver is used strictly as an orchestration aid validated against
authoritative DB version on each turn.
"""

import asyncio
import logging
import uuid
from typing import Any, Dict, Optional

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from vani.graph.nodes import (
    answer_commitment_node,
    answer_processing_node,
    answer_timeout_node,
    ask_clarification_node,
    ask_skip_confirmation_node,
    classify_skip_preference_node,
    conclusion_node,
    correction_node,
    example_clarification_node,
    finalization_node,
    follow_up_request_node,
    greeting_node,
    onboarding_node,
    pause_node,
    preparation_wait_node,
    question_assignment_node,
    question_delivery_node,
    question_request_node,
    readiness_node,
    recovery_node,
    remaining_questions_node,
    repeat_node,
    resume_node,
    route_after_q3_node,
    skill_switch_node,
    stage1_termination_node,
    voluntary_termination_node,
)
from vani.graph.state import InterviewState
from vani.guardrails.engine import guardrails
from vani.session.manager import session_manager
from vani.session.recovery import recovery_coordinator
from vani.session.schemas import SessionSnapshot
from vani.session.service import session_service

logger = logging.getLogger("vani.graph.workflow")


def _sync_legacy_cache(snap: SessionSnapshot) -> None:
    """Keeps the in-memory SessionState cache aligned with authoritative DB snapshot."""
    sess = session_manager.get_or_create(snap.session_id)
    sess.selected_skill = snap.selected_skill
    sess.selected_sub_skill = snap.selected_sub_skill
    sess.current_question_id = snap.current_question_id
    sess.primary_question_count = snap.primary_question_count
    sess.max_primary_questions = snap.max_primary_questions
    sess.follow_up_count_for_current_question = snap.follow_up_count_for_current_question
    sess.max_follow_ups_per_question = snap.max_follow_ups_per_question
    sess.current_state = snap.current_stage
    sess.previous_state = snap.previous_state
    sess.is_paused = snap.is_paused
    sess.is_completed = snap.is_completed
    sess.session_status = snap.session_status
    sess.terminal_outcome = snap.terminal_outcome
    sess.termination_reason = snap.termination_reason
    sess.off_topic_count = snap.off_topic_count
    sess.warning_level = snap.warning_level
    sess.readiness_status = snap.readiness_status
    sess.wait_reason = snap.wait_reason
    sess.wait_started_at = snap.wait_started_at
    sess.clarification_count = snap.clarification_count
    sess.question_visit_mode = snap.question_visit_mode
    sess.last_agent_utterance = snap.last_agent_utterance
    sess.revisit_queue = snap.revisit_queue
    sess.skipped_question_ids = snap.skipped_question_ids
    sess.revisited_question_ids = snap.revisited_question_ids
    sess.used_flavors = snap.used_flavors
    sess.concepts_mentioned = snap.concepts_mentioned
    sess.unclear_or_missing_concepts = snap.unclear_or_missing_concepts
    sess.presented_questions = snap.presented_question_ids
    if snap.active_question:
        aq = snap.active_question
        sess.current_question_text = aq.question_text
        sess.current_question_topic = aq.topic
        sess.current_question_flavor = aq.flavor
        sess.current_question_payload = aq.candidate_payload
        sess.current_expected_concepts = aq.server_metadata.get("expected_concepts", [])
        if aq.question_type == "CODING" or aq.flavor == "practical_coding":
            sess.current_question_mode = "coding"
            sess.current_coding_payload = aq.candidate_payload.get("coding_payload") or aq.candidate_payload.get("question_content")
        else:
            sess.current_question_mode = "voice"
            sess.current_coding_payload = None
    else:
        sess.current_question_mode = "voice"
        sess.current_coding_payload = None
        sess.current_question_payload = None


# ---------------------------------------------------------------------------
# Compiled Edge Routers
# ---------------------------------------------------------------------------

def route_from_start(state: InterviewState) -> str:
    action = state.get("current_action")
    if action in ("question_delivery", "answer_timeout", "recovery"):
        return action

    snap_raw = state.get("snapshot") or {}
    curr = snap_raw.get("current_stage") or state.get("current_state", "GREETING")
    is_paused = bool(snap_raw.get("is_paused", state.get("is_paused", False)))
    is_terminal = bool(snap_raw.get("is_terminal", False))
    primary_count = int(snap_raw.get("primary_question_count", state.get("primary_question_count", 0)))
    utterance = (state.get("candidate_utterance") or "").strip()

    if is_terminal:
        return END
    if is_paused:
        return "answer_processing"
    if primary_count > 0:
        if curr == "SKIP_CONFIRMATION":
            return "classify_skip_preference"
        return "answer_processing"
    if curr == "GREETING" and not utterance:
        return "greeting"
    return "readiness"


def route_after_readiness(state: InterviewState) -> str:
    route = state.get("stage_1_route", "end")
    if route in (
        "onboarding",
        "preparation_wait",
        "question_request",
        "pause",
        "resume",
        "termination",
        "voluntary_termination",
    ):
        return route
    return END


def route_after_next_action(state: InterviewState) -> str:
    nxt = state.get("next_action")
    if not nxt or nxt == "end":
        return END
    return nxt


def route_after_stage2(state: InterviewState) -> str:
    route = state.get("stage_2_route")
    if not route or route == "end":
        return END
    return route


def create_interview_graph() -> StateGraph:
    graph = StateGraph(InterviewState)

    # Stage 1
    graph.add_node("greeting", greeting_node)
    graph.add_node("readiness", readiness_node)
    graph.add_node("onboarding", onboarding_node)
    graph.add_node("preparation_wait", preparation_wait_node)

    # Stage 2: Question Lifecycle & Orchestration
    graph.add_node("question_request", question_request_node)
    graph.add_node("question_assignment", question_assignment_node)
    graph.add_node("question_delivery", question_delivery_node)
    graph.add_node("answer_processing", answer_processing_node)
    graph.add_node("answer_commitment", answer_commitment_node)
    graph.add_node("follow_up_request", follow_up_request_node)
    graph.add_node("repeat", repeat_node)
    graph.add_node("example_clarification", example_clarification_node)
    graph.add_node("remaining_questions", remaining_questions_node)
    graph.add_node("correction", correction_node)
    graph.add_node("skill_switch", skill_switch_node)
    graph.add_node("recovery", recovery_node)
    graph.add_node("pause", pause_node)
    graph.add_node("resume", resume_node)
    graph.add_node("ask_skip_confirmation", ask_skip_confirmation_node)
    graph.add_node("classify_skip_preference", classify_skip_preference_node)
    graph.add_node("ask_clarification", ask_clarification_node)
    graph.add_node("route_after_q3", route_after_q3_node)
    graph.add_node("answer_timeout", answer_timeout_node)

    # Stage 3: Terminal & Finalization
    graph.add_node("termination", stage1_termination_node)
    graph.add_node("voluntary_termination", voluntary_termination_node)
    graph.add_node("conclusion", conclusion_node)
    graph.add_node("finalization", finalization_node)

    # Entry routing
    graph.add_conditional_edges(
        START,
        route_from_start,
        {
            "greeting": "greeting",
            "readiness": "readiness",
            "answer_processing": "answer_processing",
            "classify_skip_preference": "classify_skip_preference",
            "question_delivery": "question_delivery",
            "answer_timeout": "answer_timeout",
            "recovery": "recovery",
            END: END,
        },
    )

    # Stage 1 edges
    graph.add_edge("greeting", END)
    graph.add_conditional_edges(
        "readiness",
        route_after_readiness,
        {
            "onboarding": "onboarding",
            "preparation_wait": "preparation_wait",
            "question_request": "question_request",
            "pause": "pause",
            "resume": "resume",
            "termination": "termination",
            "voluntary_termination": "voluntary_termination",
            END: END,
        },
    )
    graph.add_edge("onboarding", END)
    graph.add_edge("preparation_wait", END)

    # Question Lifecycle edges (Request -> Assignment -> Delivery)
    graph.add_conditional_edges(
        "question_request",
        route_after_next_action,
        {
            "question_assignment": "question_assignment",
            "route_after_q3": "route_after_q3",
            END: END,
        },
    )
    graph.add_edge("question_assignment", "question_delivery")
    graph.add_conditional_edges(
        "question_delivery",
        route_after_next_action,
        {
            "conclusion": "conclusion",
            END: END,
        },
    )

    # Answer Processing & Commitment edges
    graph.add_conditional_edges(
        "answer_processing",
        route_after_stage2,
        {
            "answer_commitment": "answer_commitment",
            "question_request": "question_request",
            "route_after_q3": "route_after_q3",
            "follow_up_request": "follow_up_request",
            "repeat": "repeat",
            "example_clarification": "example_clarification",
            "remaining_questions": "remaining_questions",
            "correction": "correction",
            "skill_switch": "skill_switch",
            "recovery": "recovery",
            "pause": "pause",
            "resume": "resume",
            "skip": "ask_skip_confirmation",
            "termination": "termination",
            "voluntary_termination": "voluntary_termination",
            "conclusion": "conclusion",
            END: END,
        },
    )
    graph.add_conditional_edges(
        "answer_commitment",
        route_after_stage2,
        {
            "follow_up_request": "follow_up_request",
            "question_request": "question_request",
            "route_after_q3": "route_after_q3",
            "conclusion": "conclusion",
            END: END,
        },
    )
    graph.add_edge("follow_up_request", END)
    graph.add_edge("correction", "answer_processing")

    # Skip & Revisit edges
    graph.add_conditional_edges(
        "ask_skip_confirmation",
        route_after_stage2,
        {"route_after_q3": "route_after_q3", END: END},
    )
    graph.add_conditional_edges(
        "classify_skip_preference",
        route_after_stage2,
        {
            "pause": "pause",
            "voluntary_termination": "voluntary_termination",
            "ask_clarification": "ask_clarification",
            "question_request": "question_request",
            "route_after_q3": "route_after_q3",
            END: END,
        },
    )
    graph.add_edge("ask_clarification", END)

    graph.add_conditional_edges(
        "route_after_q3",
        route_after_next_action,
        {
            "question_delivery": "question_delivery",
            "conclusion": "conclusion",
            END: END,
        },
    )
    graph.add_conditional_edges(
        "answer_timeout",
        route_after_next_action,
        {
            "question_request": "question_request",
            "route_after_q3": "route_after_q3",
            END: END,
        },
    )

    # Helper terminal edges
    graph.add_edge("repeat", END)
    graph.add_edge("example_clarification", END)
    graph.add_edge("remaining_questions", END)
    graph.add_edge("skill_switch", END)
    graph.add_edge("recovery", END)
    graph.add_edge("pause", END)
    graph.add_edge("resume", END)

    # Stage 3: Finalization is NEVER bypassed
    graph.add_edge("termination", "finalization")
    graph.add_edge("voluntary_termination", "finalization")
    graph.add_edge("conclusion", "finalization")
    graph.add_edge("finalization", END)

    return graph


def compile_interview_graph(custom_checkpointer: Optional[Any] = None) -> Any:
    workflow = create_interview_graph()
    if custom_checkpointer is not None:
        return workflow.compile(checkpointer=custom_checkpointer)
    return workflow.compile()


# MemorySaver is used as an orchestration aid; PostgreSQL/SQLite via SessionService is authoritative.
checkpointer = MemorySaver()
interview_graph = compile_interview_graph(custom_checkpointer=checkpointer)


class InterviewEngine:
    """Turn orchestrator synchronizing per-session locks, authoritative DB snapshots, and LangGraph."""

    def __init__(self) -> None:
        self.graph = interview_graph
        self._session_locks: Dict[str, asyncio.Lock] = {}

    def _get_session_lock(self, session_id: str) -> asyncio.Lock:
        if not session_id or not session_id.strip():
            raise ValueError("session_id must be a non-empty string")
        if session_id not in self._session_locks:
            self._session_locks[session_id] = asyncio.Lock()
        return self._session_locks[session_id]

    def cleanup_session_thread(self, session_id: str) -> None:
        self._session_locks.pop(session_id, None)
        if hasattr(checkpointer, "delete_thread"):
            try:
                checkpointer.delete_thread(session_id)
            except Exception as exc:
                logger.debug("Checkpointer cleanup skipped for %s: %s", session_id, exc)

    async def _load_authoritative_snapshot(self, session_id: str) -> SessionSnapshot:
        legacy = session_manager.get(session_id)
        skill = legacy.selected_skill if legacy and legacy.selected_skill else "Python"
        sub_skill = legacy.selected_sub_skill if legacy else None
        return await asyncio.to_thread(
            session_service.ensure_session_exists,
            session_id,
            selected_skill=skill,
            selected_sub_skill=sub_skill,
        )

    async def _run_graph_turn(
        self,
        session_id: str,
        *,
        candidate_utterance: str = "",
        input_type: str = "VOICE",
        current_action: Optional[str] = None,
    ) -> str:
        snap = await self._load_authoritative_snapshot(session_id)
        if snap.is_terminal:
            _sync_legacy_cache(snap)
            return "This interview session has already closed and concluded. Thank you for your time."

        turn_id = f"turn_{uuid.uuid4().hex[:10]}"
        corr_id = f"corr_{uuid.uuid4().hex[:10]}"

        # Reconcile any interrupted operation / stale checkpoint before executing turn
        active_op = await asyncio.to_thread(session_service.get_active_operation, session_id)
        rec_action = recovery_coordinator.reconcile_active_operation(snap, active_op)

        config = {"configurable": {"thread_id": session_id}}
        try:
            cp_state = await self.graph.aget_state(config)
            cp_values = cp_state.values if cp_state else None
            if cp_values and not recovery_coordinator.validate_checkpoint(snap, cp_values):
                self.cleanup_session_thread(session_id)
        except Exception:
            pass

        state_input = recovery_coordinator.reconstruct_interview_state(
            snap,
            turn_id=turn_id,
            correlation_id=corr_id,
            candidate_utterance=candidate_utterance,
            input_type=input_type,
        )
        if current_action:
            state_input["current_action"] = current_action
        elif rec_action.get("resume_node") == "question_delivery" and not candidate_utterance:
            state_input["current_action"] = "question_delivery"

        try:
            result = await self.graph.ainvoke(state_input, config=config)
            response = result.get("agent_response") or "Thank you. Let us proceed."
        except Exception as exc:
            logger.exception("LangGraph turn error in session %s: %s", session_id, exc)
            response = "I did not quite catch that. Could you please repeat or elaborate on your answer?"

        latest_snap = await session_service.aget_session_snapshot(session_id)
        _sync_legacy_cache(latest_snap)
        enforced = guardrails.enforce_output_length(response)

        if latest_snap.is_terminal:
            self.cleanup_session_thread(session_id)
        return enforced

    async def start_interview(self, session_id: str) -> str:
        async with self._get_session_lock(session_id):
            return await self._run_graph_turn(session_id, candidate_utterance="", input_type="SYSTEM")

    async def handle_preparation_timeout(self, session_id: str) -> str:
        async with self._get_session_lock(session_id):
            snap = await self._load_authoritative_snapshot(session_id)
            if snap.is_terminal or snap.current_stage != "PREPARATION_WAIT":
                return ""
            response = "Are you ready to proceed with your interview?"
            updated = await asyncio.to_thread(
                session_service.update_stage_state,
                session_id,
                expected_version=snap.version,
                current_stage="READINESS_CONFIRMATION",
                last_agent_utterance=response,
            )
            _sync_legacy_cache(updated)
            return response

    async def handle_confirmation_timeout(self, session_id: str) -> str:
        async with self._get_session_lock(session_id):
            snap = await self._load_authoritative_snapshot(session_id)
            if snap.is_terminal:
                return ""
            response = "That's alright. We'll close this session for now. You can take some time and try again later."
            updated = await session_service.afinalize_session(
                session_id,
                expected_version=snap.version,
                terminal_outcome="TERMINATED_BY_GUARDRAIL",
                termination_reason="CONFIRMATION_TIMEOUT",
            )
            _sync_legacy_cache(updated)
            self.cleanup_session_thread(session_id)
            return response

    async def handle_answer_timeout(self, session_id: str) -> str:
        async with self._get_session_lock(session_id):
            return await self._run_graph_turn(
                session_id,
                candidate_utterance="",
                input_type="TIMEOUT",
                current_action="answer_timeout",
            )

    async def handle_candidate_utterance(self, session_id: str, utterance: str) -> str:
        async with self._get_session_lock(session_id):
            clean = (utterance or "").strip()
            if not clean:
                return await self._run_graph_turn(
                    session_id,
                    candidate_utterance="",
                    input_type="VOICE",
                    current_action="recovery",
                )
            return await self._run_graph_turn(
                session_id,
                candidate_utterance=clean,
                input_type="VOICE",
            )


interview_engine = InterviewEngine()
