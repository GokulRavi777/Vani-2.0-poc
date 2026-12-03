"""Typed request and response contracts for Question Generation Service."""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from vani.schemas.question_contracts import QuestionFlavorEnum

GenerationQuestionType = Literal["PRIMARY", "FOLLOW_UP", "CODING"]


class QuestionGenerationRequest(BaseModel):
    """Bounded, self-contained request contract (never passes SessionState or InterviewState)."""

    request_id: str
    session_id: str
    question_type: GenerationQuestionType = "PRIMARY"
    skill_id: str
    subskill_id: Optional[str] = None
    difficulty: Optional[str] = None
    topic: Optional[str] = None
    question_order: int = 0
    previously_presented_question_ids: List[str] = Field(default_factory=list)
    previously_presented_texts: List[str] = Field(default_factory=list)
    previously_used_flavors: List[str] = Field(default_factory=list)
    concepts_explored: List[str] = Field(default_factory=list)
    remaining_primary_allowance: int = 3
    allowed_flavors: Optional[List[QuestionFlavorEnum]] = None
    qa_context_summary: str = "None"

    # Follow-up specific bounded context
    parent_question_id: Optional[str] = None
    parent_question_text: Optional[str] = None
    candidate_answer: Optional[str] = None
    concepts_identified: List[str] = Field(default_factory=list)
    missing_concepts: List[str] = Field(default_factory=list)
    follow_up_type: str = "follow_up"
    follow_up_history: List[Dict[str, Any]] = Field(default_factory=list)
    remaining_follow_up_allowance: int = 1
    generation_constraints: Dict[str, Any] = Field(default_factory=dict)


class QuestionGenerationResponse(BaseModel):
    """Structured response returned by QuestionGenerationService."""

    question_id: str
    request_id: str
    question_type: GenerationQuestionType
    flavor: QuestionFlavorEnum = "conceptual"
    question_text: str
    candidate_payload: Dict[str, Any] = Field(default_factory=dict)
    server_metadata: Dict[str, Any] = Field(default_factory=dict)
    difficulty: str = "Intermediate"
    topic: str = ""
    expected_concepts: List[str] = Field(default_factory=list)
    validation_status: Literal["VALID", "FALLBACK_USED", "FAILED"] = "VALID"
    generation_metadata: Dict[str, Any] = Field(default_factory=dict)
    provider_metadata: Dict[str, Any] = Field(default_factory=dict)
    from_cache: bool = False
