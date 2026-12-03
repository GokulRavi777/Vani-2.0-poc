"""
Thin Orchestration State for VANI 2.0 LangGraph Workflow.

Contains only turn-level orchestration, bounded read-only snapshot context,
operation tracking, and response fields. Authoritative domain state lives in
PostgreSQL/SQLite via SessionService.
"""

from typing import Any, Dict, List, Literal, Optional, TypedDict


class InterviewState(TypedDict, total=False):
    # Identifiers & Concurrency
    session_id: str
    turn_id: str
    correlation_id: str
    state_version: int

    # Turn Input
    candidate_utterance: str
    input_type: Literal["VOICE", "STRUCTURED", "CODING", "TIMEOUT", "SYSTEM"]
    structured_submission_reference: Optional[str]
    is_correction: bool

    # Bounded Immutable Session Snapshot (read-only context for graph decisions)
    snapshot: Dict[str, Any]
    selected_skill: Optional[str]
    selected_sub_skill: Optional[str]
    current_question_id: Optional[str]
    current_question_text: Optional[str]
    current_question_topic: Optional[str]
    current_expected_concepts: List[str]
    primary_question_count: int
    max_primary_questions: int
    follow_up_count_for_current_question: int
    max_follow_ups_per_question: int
    question_visit_mode: Literal["INITIAL", "REVISIT"]

    # Orchestration & Routing
    current_state: str
    current_action: Optional[str]
    next_action: Optional[str]
    routing_decision: Optional[str]
    stage_1_route: Optional[str]
    stage_2_route: Optional[str]
    operation_id: Optional[str]
    operation_status: Optional[str]
    generation_request_id: Optional[str]
    current_service_result: Optional[Dict[str, Any]]

    # Turn-Specific Ephemeral Controls
    current_intent: Optional[str]
    ack_text: Optional[str]
    wait_reason: Optional[str]
    skip_preference: Optional[str]
    clarification_retry_count: int
    termination_reason: Optional[str]
    terminal_outcome: Optional[str]
    is_paused: bool
    is_completed: bool

    # Response
    agent_response: str
    response_type: Optional[str]
    question_payload: Optional[Dict[str, Any]]
    error_code: Optional[str]
    retryable: bool
