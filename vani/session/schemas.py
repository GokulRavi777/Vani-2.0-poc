"""Typed DTOs and snapshots for the VANI 2.0 Session Service."""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

QuestionLifecycleStatus = Literal[
    "GENERATED",
    "ASSIGNED",
    "DELIVERY_PENDING",
    "DELIVERED",
    "ANSWERED",
    "GENERATION_FAILED",
    "ASSIGNMENT_FAILED",
    "DELIVERY_FAILED",
    "SKIPPED",
    "TIMED_OUT",
]

OperationStatus = Literal[
    "PENDING",
    "IN_PROGRESS",
    "SUCCEEDED",
    "FAILED",
    "UNKNOWN",
]


class QuestionRecordDTO(BaseModel):
    question_id: str
    session_id: str
    generation_request_id: Optional[str] = None
    question_type: Literal["PRIMARY", "FOLLOW_UP", "CODING"] = "PRIMARY"
    flavor: str = "conceptual"
    question_text: str
    candidate_payload: Dict[str, Any] = Field(default_factory=dict)
    server_metadata: Dict[str, Any] = Field(default_factory=dict)
    topic: str = ""
    difficulty: str = "Intermediate"
    question_order: int = 1
    visit_mode: str = "INITIAL"
    assignment_status: str = "ASSIGNED"
    delivery_status: str = "DELIVERY_PENDING"
    clarification_count: int = 0
    revisit_allowed: bool = True
    revisit_used: bool = False
    revisit_count: int = 0


class CandidateAnswerDTO(BaseModel):
    answer_id: str
    session_id: str
    question_id: str
    turn_id: Optional[str] = None
    idempotency_key: Optional[str] = None
    answer_content: str
    answer_status: str = "COMMITTED"
    answer_type: str = "VOICE"
    evaluation: Dict[str, Any] = Field(default_factory=dict)


class ExternalOperationDTO(BaseModel):
    operation_id: str
    session_id: str
    turn_id: Optional[str] = None
    operation_type: str
    idempotency_key: str
    status: OperationStatus = "PENDING"
    request_data: Dict[str, Any] = Field(default_factory=dict)
    result_data: Dict[str, Any] = Field(default_factory=dict)
    error_info: Optional[str] = None


class SessionSnapshot(BaseModel):
    """Immutable bounded read-only snapshot of authoritative persisted session state."""

    session_id: str
    candidate_id: str
    room_name: str
    selected_skill: str
    selected_sub_skill: Optional[str] = None
    session_status: str
    terminal_outcome: Optional[str] = None
    termination_reason: Optional[str] = None
    version: int
    current_stage: str
    previous_state: Optional[str] = None
    current_question_id: Optional[str] = None
    primary_question_count: int
    max_primary_questions: int
    follow_up_count_for_current_question: int
    max_follow_ups_per_question: int
    is_paused: bool
    is_completed: bool
    off_topic_count: int
    warning_level: int
    readiness_status: str
    wait_reason: Optional[str] = None
    wait_started_at: Optional[float] = None
    clarification_count: int
    question_visit_mode: str
    last_agent_utterance: str
    revisit_queue: List[Dict[str, Any]] = Field(default_factory=list)
    skipped_question_ids: List[str] = Field(default_factory=list)
    revisited_question_ids: List[str] = Field(default_factory=list)
    used_flavors: List[str] = Field(default_factory=list)
    concepts_mentioned: List[str] = Field(default_factory=list)
    unclear_or_missing_concepts: List[str] = Field(default_factory=list)
    presented_question_ids: List[str] = Field(default_factory=list)
    active_question: Optional[QuestionRecordDTO] = None
    is_terminal: bool = False
