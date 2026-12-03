"""
Canonical Question & Response Contracts for VANI 2.0 Dynamic Question Flavors.

Separates candidate-visible payloads from server-only evaluation metadata so that
correct answers, rubrics, expected outputs, hidden test cases, and internal
generation instructions are never exposed through candidate-facing APIs.
"""

from typing import Any, Dict, List, Literal, Optional, Union
from pydantic import BaseModel, Field

QuestionFlavorEnum = Literal[
    "conceptual",
    "mcq",
    "msq",
    "output_prediction",
    "debugging",
    "practical_coding",
    "scenario_based",
]

ResponseModeEnum = Literal[
    "voice",
    "single_choice",
    "multiple_choice",
    "text_output",
    "coding_submission",
]


# ---------------------------------------------------------------------------
# Flavor-Specific Candidate-Visible Content Schemas
# ---------------------------------------------------------------------------

class ConceptualContent(BaseModel):
    flavor: Literal["conceptual"] = "conceptual"
    prompt_text: str
    spoken_prompt: Optional[str] = None


class ChoiceOption(BaseModel):
    option_id: str
    text: str


class MCQContent(BaseModel):
    flavor: Literal["mcq"] = "mcq"
    prompt_text: str
    spoken_prompt: Optional[str] = None
    options: List[ChoiceOption] = Field(min_length=2)


class MSQContent(BaseModel):
    flavor: Literal["msq"] = "msq"
    prompt_text: str
    spoken_prompt: Optional[str] = None
    options: List[ChoiceOption] = Field(min_length=2)
    min_selections: int = 1
    max_selections: Optional[int] = None


class OutputPredictionContent(BaseModel):
    flavor: Literal["output_prediction"] = "output_prediction"
    prompt_text: str
    spoken_prompt: Optional[str] = None
    language: str = "python"
    code_snippet: str
    input_description: Optional[str] = None


class DebuggingContent(BaseModel):
    flavor: Literal["debugging"] = "debugging"
    prompt_text: str
    spoken_prompt: Optional[str] = None
    language: str = "python"
    buggy_code: str
    symptom_description: Optional[str] = None


class PracticalCodingContent(BaseModel):
    flavor: Literal["practical_coding"] = "practical_coding"
    problem_title: str
    problem_statement: str
    spoken_prompt: Optional[str] = None
    language: str = "python"
    function_name: str = "solve"
    starter_code: str = ""
    constraints: List[str] = Field(default_factory=list)
    sample_tests: List[Dict[str, Any]] = Field(default_factory=list)
    workspace_url: Optional[str] = None
    challenge_token: Optional[str] = None
    time_limit_seconds: float = 5.0
    memory_limit_mb: int = 128


class ScenarioBasedContent(BaseModel):
    flavor: Literal["scenario_based"] = "scenario_based"
    scenario_context: str
    prompt_text: str
    spoken_prompt: Optional[str] = None


QuestionContent = Union[
    ConceptualContent,
    MCQContent,
    MSQContent,
    OutputPredictionContent,
    DebuggingContent,
    PracticalCodingContent,
    ScenarioBasedContent,
]


# ---------------------------------------------------------------------------
# Response Schema & Candidate-Facing Question Contract
# ---------------------------------------------------------------------------

class ResponseSchema(BaseModel):
    mode: ResponseModeEnum
    required_fields: List[str] = Field(default_factory=list)
    allow_voice_fallback: bool = False
    instructions: Optional[str] = None


class CandidateQuestionPayload(BaseModel):
    """Candidate-safe structured question contract (never includes answers/rubrics)."""

    question_id: str
    session_id: str
    flavor: QuestionFlavorEnum
    skill: str
    subskill: Optional[str] = None
    topic: str
    difficulty: str
    question_content: QuestionContent = Field(discriminator="flavor")
    response_schema: ResponseSchema
    assessment_objective: str


# ---------------------------------------------------------------------------
# Server-Only Evaluation Metadata & Internal Question Record
# ---------------------------------------------------------------------------

class ScoringConfig(BaseModel):
    max_score: float = 1.0
    partial_credit: bool = False
    penalty_per_wrong_option: float = 0.0


class ServerQuestionMetadata(BaseModel):
    """Server-only metadata; must never be serialized to candidate-facing APIs."""

    correct_option_id: Optional[str] = None
    correct_option_ids: List[str] = Field(default_factory=list)
    expected_output: Optional[str] = None
    output_match_mode: Literal["exact", "normalized_whitespace", "regex"] = "normalized_whitespace"
    evaluation_rubric: List[str] = Field(default_factory=list)
    expected_concepts: List[str] = Field(default_factory=list)
    defect_summary: Optional[str] = None
    hidden_test_cases: List[Dict[str, Any]] = Field(default_factory=list)
    scoring_config: ScoringConfig = Field(default_factory=ScoringConfig)
    internal_generation_instructions: Optional[str] = None


class GeneratedQuestionRecord(BaseModel):
    """Internal server-side aggregate pairing candidate payload with server-only metadata."""

    candidate_payload: CandidateQuestionPayload
    server_metadata: ServerQuestionMetadata = Field(default_factory=ServerQuestionMetadata)

    def to_candidate_payload(self) -> CandidateQuestionPayload:
        """Returns a strict copy of candidate-visible data with zero server metadata."""
        return self.candidate_payload.model_copy(deep=True)


# ---------------------------------------------------------------------------
# Candidate Response & Unified Evaluation Contracts
# ---------------------------------------------------------------------------

class VoiceResponsePayload(BaseModel):
    transcript: str


class MCQResponsePayload(BaseModel):
    selected_option_id: str


class MSQResponsePayload(BaseModel):
    selected_option_ids: List[str] = Field(min_length=1)


class OutputPredictionResponsePayload(BaseModel):
    predicted_output: str


class CodingResponsePayload(BaseModel):
    code: str
    challenge_token: Optional[str] = None
    sandbox_result: Dict[str, Any] = Field(default_factory=dict)
    proctoring_events: List[Dict[str, Any]] = Field(default_factory=list)


class UnifiedEvaluationResult(BaseModel):
    question_id: str
    flavor: QuestionFlavorEnum
    is_correct: Optional[bool] = None
    score: float = 0.0
    max_score: float = 1.0
    concepts_identified: List[str] = Field(default_factory=list)
    missing_concepts: List[str] = Field(default_factory=list)
    feedback: str = ""
    evaluation_mode: Literal["deterministic", "llm_rubric", "coding_sandbox"]


class UnifiedAnswerSubmission(BaseModel):
    submission_id: str
    session_id: str
    question_id: str
    flavor: QuestionFlavorEnum
    candidate_response: Dict[str, Any]
    submitted_at: float
    validation_status: Literal["VALID", "INVALID", "PENDING"] = "PENDING"
    validation_errors: List[str] = Field(default_factory=list)
    evaluation_result: Optional[UnifiedEvaluationResult] = None
