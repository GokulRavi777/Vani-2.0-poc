"""
Flavor-Specific Question Generation & Validation Strategies for VANI 2.0.

Implements the 7 question flavors via Python strategy classes without
creating separate LangGraph nodes per flavor.
"""

import uuid
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Tuple

from vani.llm.question_planner import QuestionPlanDecision
from vani.schemas.question_contracts import (
    CandidateQuestionPayload,
    ChoiceOption,
    ConceptualContent,
    DebuggingContent,
    GeneratedQuestionRecord,
    MCQContent,
    MSQContent,
    OutputPredictionContent,
    PracticalCodingContent,
    QuestionFlavorEnum,
    ResponseModeEnum,
    ResponseSchema,
    ScenarioBasedContent,
    ScoringConfig,
    ServerQuestionMetadata,
)


def _is_duplicate(prompt_text: str, presented_questions: List[str]) -> bool:
    norm = prompt_text.strip().lower()
    return any(norm == p.strip().lower() for p in presented_questions if p)


def _spoken_safe_check(text: str, max_words: int = 55) -> Tuple[bool, str]:
    if not text or len(text.strip()) < 10:
        return False, "Spoken question is too short or empty."
    if len(text.split()) > max_words:
        return False, f"Spoken question exceeds {max_words} words."
    if text.count("?") > 1:
        return False, "Spoken question contains multiple question marks."
    if any(ch in text for ch in ("*", "`", "#", "{", "}")):
        return False, "Spoken question contains markdown or code syntax."
    return True, "Valid"


class QuestionFlavorStrategy(ABC):
    """Base strategy defining prompt construction, parsing, validation, and fallback."""

    flavor: QuestionFlavorEnum
    response_mode: ResponseModeEnum
    required_fields: List[str]

    @abstractmethod
    def build_generation_prompt(
        self,
        *,
        plan: QuestionPlanDecision,
        skill: str,
        subskill: Optional[str],
        previously_asked: List[str],
        concepts_explored: List[str],
        db_few_shot_prompt: str = "",
    ) -> str:
        """Builds the LLM prompt for generating this flavor."""

    @abstractmethod
    def parse_generated_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
        raw: Dict[str, Any],
    ) -> GeneratedQuestionRecord:
        """Parses LLM JSON into a GeneratedQuestionRecord."""

    @abstractmethod
    def validate_record(
        self,
        record: GeneratedQuestionRecord,
        presented_questions: List[str],
    ) -> Tuple[bool, str]:
        """Validates flavor-specific structural and quality rules."""

    @abstractmethod
    def build_fallback_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
    ) -> GeneratedQuestionRecord:
        """Returns a deterministic fallback record if LLM generation/validation fails."""

    def _new_question_id(self, skill: str) -> str:
        return f"{skill.lower()}_{self.flavor}_{uuid.uuid4().hex[:8]}"


class ConceptualStrategy(QuestionFlavorStrategy):
    flavor: QuestionFlavorEnum = "conceptual"
    response_mode: ResponseModeEnum = "voice"
    required_fields = ["transcript"]

    def build_generation_prompt(
        self,
        *,
        plan: QuestionPlanDecision,
        skill: str,
        subskill: Optional[str],
        previously_asked: List[str],
        concepts_explored: List[str],
        db_few_shot_prompt: str = "",
    ) -> str:
        return f"""Generate ONE spoken conceptual technical interview question.
- Skill: {skill} ({subskill or skill})
- Topic: {plan.topic}
- Difficulty: {plan.difficulty}
- Assessment Objective: {plan.assessment_objective}
- Planner Guidance: {plan.generation_instructions or 'Test deep conceptual understanding.'}
- Previously Asked (DO NOT REPEAT): {previously_asked or 'None'}
- Concepts Explored: {concepts_explored or 'None'}

Constraints:
1. Exactly ONE conversational spoken question (15-35 words), ending with a single '?'.
2. Zero markdown, asterisks, backticks, or code snippets.
3. Output strictly valid JSON:
{{
  "prompt_text": "The spoken conceptual question?",
  "expected_concepts": ["concept1", "concept2", "concept3"],
  "evaluation_rubric": ["Criterion 1", "Criterion 2"]
}}"""

    def parse_generated_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
        raw: Dict[str, Any],
    ) -> GeneratedQuestionRecord:
        prompt_text = str(raw.get("prompt_text") or raw.get("question_text") or "").strip()
        return GeneratedQuestionRecord(
            candidate_payload=CandidateQuestionPayload(
                question_id=self._new_question_id(skill),
                session_id=session_id,
                flavor="conceptual",
                skill=skill,
                subskill=subskill,
                topic=plan.topic,
                difficulty=plan.difficulty,
                question_content=ConceptualContent(
                    prompt_text=prompt_text,
                    spoken_prompt=prompt_text,
                ),
                response_schema=ResponseSchema(
                    mode="voice",
                    required_fields=self.required_fields,
                    instructions="Answer verbally using your microphone.",
                ),
                assessment_objective=plan.assessment_objective,
            ),
            server_metadata=ServerQuestionMetadata(
                expected_concepts=list(raw.get("expected_concepts") or [plan.topic]),
                evaluation_rubric=list(raw.get("evaluation_rubric") or ["Clear explanation of core mechanism"]),
                internal_generation_instructions=plan.generation_instructions,
            ),
        )

    def validate_record(self, record: GeneratedQuestionRecord, presented_questions: List[str]) -> Tuple[bool, str]:
        content = record.candidate_payload.question_content
        if not isinstance(content, ConceptualContent):
            return False, "Mismatched content type for conceptual flavor."
        if _is_duplicate(content.prompt_text, presented_questions):
            return False, "Duplicate conceptual question."
        return _spoken_safe_check(content.prompt_text)

    def build_fallback_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
    ) -> GeneratedQuestionRecord:
        text = f"Could you explain how {plan.topic} works in {skill} and what trade-offs it introduces?"
        return self.parse_generated_record(
            session_id=session_id,
            skill=skill,
            subskill=subskill,
            plan=plan,
            raw={
                "prompt_text": text,
                "expected_concepts": [plan.topic, "trade-offs", "practical usage"],
                "evaluation_rubric": ["Defines mechanism", "Identifies trade-offs"],
            },
        )


class MCQStrategy(QuestionFlavorStrategy):
    flavor: QuestionFlavorEnum = "mcq"
    response_mode: ResponseModeEnum = "single_choice"
    required_fields = ["selected_option_id"]

    def build_generation_prompt(
        self,
        *,
        plan: QuestionPlanDecision,
        skill: str,
        subskill: Optional[str],
        previously_asked: List[str],
        concepts_explored: List[str],
        db_few_shot_prompt: str = "",
    ) -> str:
        return f"""Generate ONE single-choice MCQ technical interview question.
- Skill: {skill} ({subskill or skill})
- Topic: {plan.topic}
- Difficulty: {plan.difficulty}
- Assessment Objective: {plan.assessment_objective}
- Previously Asked: {previously_asked or 'None'}

Constraints:
1. Provide exactly 4 clear, unambiguous options with IDs "a", "b", "c", "d".
2. Exactly ONE option must be correct.
3. Output strictly valid JSON:
{{
  "prompt_text": "Clear question stem",
  "spoken_prompt": "Short spoken intro telling the candidate to pick one option on screen.",
  "options": [
    {{"option_id": "a", "text": "..."}},
    {{"option_id": "b", "text": "..."}},
    {{"option_id": "c", "text": "..."}},
    {{"option_id": "d", "text": "..."}}
  ],
  "correct_option_id": "b",
  "expected_concepts": ["concept1"]
}}"""

    def parse_generated_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
        raw: Dict[str, Any],
    ) -> GeneratedQuestionRecord:
        raw_opts = raw.get("options") or []
        options = [
            ChoiceOption(option_id=str(o.get("option_id", "")).strip(), text=str(o.get("text", "")).strip())
            for o in raw_opts
            if isinstance(o, dict) and o.get("option_id") and o.get("text")
        ]
        prompt_text = str(raw.get("prompt_text") or "").strip()
        spoken = str(raw.get("spoken_prompt") or f"Please select the best answer on your screen for this {plan.topic} question.").strip()
        return GeneratedQuestionRecord(
            candidate_payload=CandidateQuestionPayload(
                question_id=self._new_question_id(skill),
                session_id=session_id,
                flavor="mcq",
                skill=skill,
                subskill=subskill,
                topic=plan.topic,
                difficulty=plan.difficulty,
                question_content=MCQContent(
                    prompt_text=prompt_text,
                    spoken_prompt=spoken,
                    options=options if len(options) >= 2 else [
                        ChoiceOption(option_id="a", text="Option A"),
                        ChoiceOption(option_id="b", text="Option B"),
                    ],
                ),
                response_schema=ResponseSchema(
                    mode="single_choice",
                    required_fields=self.required_fields,
                    instructions="Select one option and click Submit.",
                ),
                assessment_objective=plan.assessment_objective,
            ),
            server_metadata=ServerQuestionMetadata(
                correct_option_id=str(raw.get("correct_option_id") or "").strip(),
                expected_concepts=list(raw.get("expected_concepts") or [plan.topic]),
                scoring_config=ScoringConfig(max_score=1.0, partial_credit=False),
                internal_generation_instructions=plan.generation_instructions,
            ),
        )

    def validate_record(self, record: GeneratedQuestionRecord, presented_questions: List[str]) -> Tuple[bool, str]:
        content = record.candidate_payload.question_content
        if not isinstance(content, MCQContent):
            return False, "Mismatched content type for mcq flavor."
        if len(content.prompt_text.strip()) < 10:
            return False, "MCQ prompt is too short."
        if _is_duplicate(content.prompt_text, presented_questions):
            return False, "Duplicate MCQ prompt."
        if len(content.options) < 3:
            return False, "MCQ must have at least 3 options."
        opt_ids = [o.option_id for o in content.options]
        if len(set(opt_ids)) != len(opt_ids):
            return False, "MCQ option IDs must be unique."
        if record.server_metadata.correct_option_id not in opt_ids:
            return False, "MCQ correct_option_id must match one of the options."
        return True, "Valid"

    def build_fallback_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
    ) -> GeneratedQuestionRecord:
        return self.parse_generated_record(
            session_id=session_id,
            skill=skill,
            subskill=subskill,
            plan=plan,
            raw={
                "prompt_text": f"In {skill}, which statement best describes a key property of {plan.topic}?",
                "spoken_prompt": f"I have displayed a multiple-choice question on {plan.topic}. Please select one option.",
                "options": [
                    {"option_id": "a", "text": "It prioritizes correctness and predictable behavior."},
                    {"option_id": "b", "text": "It disables all runtime checks by default."},
                    {"option_id": "c", "text": "It is only available in legacy versions."},
                    {"option_id": "d", "text": "It cannot be used with standard libraries."},
                ],
                "correct_option_id": "a",
                "expected_concepts": [plan.topic],
            },
        )


class MSQStrategy(QuestionFlavorStrategy):
    flavor: QuestionFlavorEnum = "msq"
    response_mode: ResponseModeEnum = "multiple_choice"
    required_fields = ["selected_option_ids"]

    def build_generation_prompt(
        self,
        *,
        plan: QuestionPlanDecision,
        skill: str,
        subskill: Optional[str],
        previously_asked: List[str],
        concepts_explored: List[str],
        db_few_shot_prompt: str = "",
    ) -> str:
        return f"""Generate ONE multi-select MSQ technical interview question (multiple correct options).
- Skill: {skill} ({subskill or skill})
- Topic: {plan.topic}
- Difficulty: {plan.difficulty}
- Assessment Objective: {plan.assessment_objective}
- Previously Asked: {previously_asked or 'None'}

Constraints:
1. Provide 4 options ("a", "b", "c", "d") where 2 or 3 options are correct.
2. Output strictly valid JSON:
{{
  "prompt_text": "Select all statements that apply...",
  "spoken_prompt": "Please select all correct options on your screen and submit.",
  "options": [
    {{"option_id": "a", "text": "..."}},
    {{"option_id": "b", "text": "..."}},
    {{"option_id": "c", "text": "..."}},
    {{"option_id": "d", "text": "..."}}
  ],
  "correct_option_ids": ["a", "c"],
  "expected_concepts": ["concept1"]
}}"""

    def parse_generated_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
        raw: Dict[str, Any],
    ) -> GeneratedQuestionRecord:
        raw_opts = raw.get("options") or []
        options = [
            ChoiceOption(option_id=str(o.get("option_id", "")).strip(), text=str(o.get("text", "")).strip())
            for o in raw_opts
            if isinstance(o, dict) and o.get("option_id") and o.get("text")
        ]
        prompt_text = str(raw.get("prompt_text") or "").strip()
        spoken = str(raw.get("spoken_prompt") or f"Please select all correct options for this {plan.topic} question.").strip()
        correct_ids = [str(x).strip() for x in (raw.get("correct_option_ids") or []) if str(x).strip()]
        return GeneratedQuestionRecord(
            candidate_payload=CandidateQuestionPayload(
                question_id=self._new_question_id(skill),
                session_id=session_id,
                flavor="msq",
                skill=skill,
                subskill=subskill,
                topic=plan.topic,
                difficulty=plan.difficulty,
                question_content=MSQContent(
                    prompt_text=prompt_text,
                    spoken_prompt=spoken,
                    options=options if len(options) >= 2 else [
                        ChoiceOption(option_id="a", text="Option A"),
                        ChoiceOption(option_id="b", text="Option B"),
                    ],
                    min_selections=1,
                    max_selections=len(options) or 4,
                ),
                response_schema=ResponseSchema(
                    mode="multiple_choice",
                    required_fields=self.required_fields,
                    instructions="Select all applicable options and click Submit.",
                ),
                assessment_objective=plan.assessment_objective,
            ),
            server_metadata=ServerQuestionMetadata(
                correct_option_ids=correct_ids,
                expected_concepts=list(raw.get("expected_concepts") or [plan.topic]),
                scoring_config=ScoringConfig(max_score=1.0, partial_credit=True, penalty_per_wrong_option=0.25),
                internal_generation_instructions=plan.generation_instructions,
            ),
        )

    def validate_record(self, record: GeneratedQuestionRecord, presented_questions: List[str]) -> Tuple[bool, str]:
        content = record.candidate_payload.question_content
        if not isinstance(content, MSQContent):
            return False, "Mismatched content type for msq flavor."
        if len(content.prompt_text.strip()) < 10:
            return False, "MSQ prompt is too short."
        if _is_duplicate(content.prompt_text, presented_questions):
            return False, "Duplicate MSQ prompt."
        if len(content.options) < 3:
            return False, "MSQ must have at least 3 options."
        opt_ids = {o.option_id for o in content.options}
        correct = set(record.server_metadata.correct_option_ids)
        if len(correct) < 2 or not correct.issubset(opt_ids):
            return False, "MSQ must have at least 2 valid correct_option_ids."
        return True, "Valid"

    def build_fallback_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
    ) -> GeneratedQuestionRecord:
        return self.parse_generated_record(
            session_id=session_id,
            skill=skill,
            subskill=subskill,
            plan=plan,
            raw={
                "prompt_text": f"Select all best practices that apply when working with {plan.topic} in {skill}.",
                "spoken_prompt": f"I have shown a multi-select question on {plan.topic}. Select all that apply.",
                "options": [
                    {"option_id": "a", "text": "Handle edge cases and invalid inputs explicitly."},
                    {"option_id": "b", "text": "Write clear, maintainable abstractions."},
                    {"option_id": "c", "text": "Ignore resource cleanup in production."},
                    {"option_id": "d", "text": "Avoid any form of automated testing."},
                ],
                "correct_option_ids": ["a", "b"],
                "expected_concepts": [plan.topic],
            },
        )


class OutputPredictionStrategy(QuestionFlavorStrategy):
    flavor: QuestionFlavorEnum = "output_prediction"
    response_mode: ResponseModeEnum = "text_output"
    required_fields = ["predicted_output"]

    def build_generation_prompt(
        self,
        *,
        plan: QuestionPlanDecision,
        skill: str,
        subskill: Optional[str],
        previously_asked: List[str],
        concepts_explored: List[str],
        db_few_shot_prompt: str = "",
    ) -> str:
        return f"""Generate ONE output prediction technical interview question.
- Skill: {skill} ({subskill or skill})
- Topic: {plan.topic}
- Difficulty: {plan.difficulty}
- Assessment Objective: {plan.assessment_objective}
- Previously Asked: {previously_asked or 'None'}

Constraints:
1. Provide a short, deterministic code snippet (3-12 lines) with unambiguous output.
2. Output strictly valid JSON:
{{
  "prompt_text": "What will the following code print?",
  "spoken_prompt": "Take a look at the code snippet on your screen and enter its exact output.",
  "language": "python",
  "code_snippet": "x = [1, 2]\\nprint(len(x))",
  "expected_output": "2",
  "expected_concepts": ["concept1"]
}}"""

    def parse_generated_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
        raw: Dict[str, Any],
    ) -> GeneratedQuestionRecord:
        prompt_text = str(raw.get("prompt_text") or "What is the exact output of this code?").strip()
        spoken = str(raw.get("spoken_prompt") or "Look at the code on your screen and submit the exact output.").strip()
        return GeneratedQuestionRecord(
            candidate_payload=CandidateQuestionPayload(
                question_id=self._new_question_id(skill),
                session_id=session_id,
                flavor="output_prediction",
                skill=skill,
                subskill=subskill,
                topic=plan.topic,
                difficulty=plan.difficulty,
                question_content=OutputPredictionContent(
                    prompt_text=prompt_text,
                    spoken_prompt=spoken,
                    language=str(raw.get("language") or "python").lower(),
                    code_snippet=str(raw.get("code_snippet") or "").strip(),
                    input_description=raw.get("input_description"),
                ),
                response_schema=ResponseSchema(
                    mode="text_output",
                    required_fields=self.required_fields,
                    instructions="Enter the exact printed output and click Submit.",
                ),
                assessment_objective=plan.assessment_objective,
            ),
            server_metadata=ServerQuestionMetadata(
                expected_output=str(raw.get("expected_output") or "").strip(),
                output_match_mode="normalized_whitespace",
                expected_concepts=list(raw.get("expected_concepts") or [plan.topic]),
                internal_generation_instructions=plan.generation_instructions,
            ),
        )

    def validate_record(self, record: GeneratedQuestionRecord, presented_questions: List[str]) -> Tuple[bool, str]:
        content = record.candidate_payload.question_content
        if not isinstance(content, OutputPredictionContent):
            return False, "Mismatched content type for output_prediction flavor."
        if len(content.code_snippet.strip()) < 5:
            return False, "Output prediction code_snippet is missing or too short."
        if not (record.server_metadata.expected_output or "").strip():
            return False, "Output prediction requires non-empty expected_output."
        if _is_duplicate(content.code_snippet, presented_questions):
            return False, "Duplicate output prediction snippet."
        return True, "Valid"

    def build_fallback_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
    ) -> GeneratedQuestionRecord:
        return self.parse_generated_record(
            session_id=session_id,
            skill=skill,
            subskill=subskill,
            plan=plan,
            raw={
                "prompt_text": "What will the following Python snippet print?",
                "spoken_prompt": "Please review the code snippet on your screen and enter its exact output.",
                "language": "python",
                "code_snippet": "nums = [1, 2, 3]\nalias = nums\nalias.append(4)\nprint(len(nums))",
                "expected_output": "4",
                "expected_concepts": ["aliasing", "mutable list reference"],
            },
        )


class DebuggingStrategy(QuestionFlavorStrategy):
    flavor: QuestionFlavorEnum = "debugging"
    response_mode: ResponseModeEnum = "voice"
    required_fields = ["transcript"]

    def build_generation_prompt(
        self,
        *,
        plan: QuestionPlanDecision,
        skill: str,
        subskill: Optional[str],
        previously_asked: List[str],
        concepts_explored: List[str],
        db_few_shot_prompt: str = "",
    ) -> str:
        return f"""Generate ONE debugging interview question (buggy code displayed, candidate answers by voice).
- Skill: {skill} ({subskill or skill})
- Topic: {plan.topic}
- Difficulty: {plan.difficulty}
- Assessment Objective: {plan.assessment_objective}
- Previously Asked: {previously_asked or 'None'}

Constraints:
1. Provide a concise code snippet (4-15 lines) with one clear logical or runtime defect.
2. Output strictly valid JSON:
{{
  "prompt_text": "Inspect the code on screen and explain the bug and how to fix it.",
  "spoken_prompt": "I have displayed a buggy snippet on your screen. Walk me through what is wrong and how you would fix it.",
  "language": "python",
  "buggy_code": "def add_item(item, bucket=[]):\\n    bucket.append(item)\\n    return bucket",
  "symptom_description": "Subsequent calls share previous items.",
  "defect_summary": "Mutable default argument persists across calls.",
  "expected_concepts": ["mutable default argument", "None sentinel"],
  "evaluation_rubric": ["Identifies shared default list", "Proposes None default"]
}}"""

    def parse_generated_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
        raw: Dict[str, Any],
    ) -> GeneratedQuestionRecord:
        prompt_text = str(raw.get("prompt_text") or "Identify the bug in the code and explain how to fix it.").strip()
        spoken = str(raw.get("spoken_prompt") or prompt_text).strip()
        return GeneratedQuestionRecord(
            candidate_payload=CandidateQuestionPayload(
                question_id=self._new_question_id(skill),
                session_id=session_id,
                flavor="debugging",
                skill=skill,
                subskill=subskill,
                topic=plan.topic,
                difficulty=plan.difficulty,
                question_content=DebuggingContent(
                    prompt_text=prompt_text,
                    spoken_prompt=spoken,
                    language=str(raw.get("language") or "python").lower(),
                    buggy_code=str(raw.get("buggy_code") or "").strip(),
                    symptom_description=raw.get("symptom_description"),
                ),
                response_schema=ResponseSchema(
                    mode="voice",
                    required_fields=self.required_fields,
                    instructions="Explain the defect and fix verbally.",
                ),
                assessment_objective=plan.assessment_objective,
            ),
            server_metadata=ServerQuestionMetadata(
                defect_summary=str(raw.get("defect_summary") or "").strip() or None,
                expected_concepts=list(raw.get("expected_concepts") or [plan.topic]),
                evaluation_rubric=list(raw.get("evaluation_rubric") or ["Identifies root cause", "Proposes valid fix"]),
                internal_generation_instructions=plan.generation_instructions,
            ),
        )

    def validate_record(self, record: GeneratedQuestionRecord, presented_questions: List[str]) -> Tuple[bool, str]:
        content = record.candidate_payload.question_content
        if not isinstance(content, DebuggingContent):
            return False, "Mismatched content type for debugging flavor."
        if len(content.buggy_code.strip()) < 8:
            return False, "Debugging question requires non-empty buggy_code."
        if len(content.prompt_text.strip()) < 10:
            return False, "Debugging prompt_text is too short."
        if _is_duplicate(content.buggy_code, presented_questions):
            return False, "Duplicate debugging snippet."
        return True, "Valid"

    def build_fallback_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
    ) -> GeneratedQuestionRecord:
        return self.parse_generated_record(
            session_id=session_id,
            skill=skill,
            subskill=subskill,
            plan=plan,
            raw={
                "prompt_text": "What bug exists in this function and how would you fix it?",
                "spoken_prompt": "Look at the function on your screen. What bug do you see, and how would you fix it?",
                "language": "python",
                "buggy_code": "def append_tag(tag, tags=[]):\n    tags.append(tag)\n    return tags",
                "symptom_description": "Tags accumulate across unrelated function calls.",
                "defect_summary": "Mutable default list argument is shared across invocations.",
                "expected_concepts": ["mutable default argument", "None default"],
                "evaluation_rubric": ["Identifies shared default list", "Uses None sentinel"],
            },
        )


class PracticalCodingStrategy(QuestionFlavorStrategy):
    flavor: QuestionFlavorEnum = "practical_coding"
    response_mode: ResponseModeEnum = "coding_submission"
    required_fields = ["code"]

    def build_generation_prompt(
        self,
        *,
        plan: QuestionPlanDecision,
        skill: str,
        subskill: Optional[str],
        previously_asked: List[str],
        concepts_explored: List[str],
        db_few_shot_prompt: str = "",
    ) -> str:
        return f"""Generate ONE practical coding challenge for {skill} ({subskill or skill}).
Topic: {plan.topic} | Difficulty: {plan.difficulty} | Objective: {plan.assessment_objective}
Output strictly valid JSON with problem_title, problem_statement, function_name, starter_code, constraints, sample_tests, hidden_tests."""

    def parse_generated_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
        raw: Dict[str, Any],
    ) -> GeneratedQuestionRecord:
        title = str(raw.get("problem_title") or "Coding Exercise").strip()
        statement = str(raw.get("problem_statement") or "").strip()
        spoken = str(
            raw.get("spoken_prompt")
            or f"I have opened the code editor for {title}. Write your solution, run your tests, and click Submit when ready."
        ).strip()
        return GeneratedQuestionRecord(
            candidate_payload=CandidateQuestionPayload(
                question_id=str(raw.get("id") or self._new_question_id(skill)),
                session_id=session_id,
                flavor="practical_coding",
                skill=skill,
                subskill=subskill,
                topic=plan.topic,
                difficulty=plan.difficulty,
                question_content=PracticalCodingContent(
                    problem_title=title,
                    problem_statement=statement,
                    spoken_prompt=spoken,
                    language=str(raw.get("language") or "python").lower(),
                    function_name=str(raw.get("function_name") or "solve"),
                    starter_code=str(raw.get("starter_code") or "def solve():\n    pass\n"),
                    constraints=list(raw.get("constraints") or []),
                    sample_tests=list(raw.get("sample_tests") or []),
                    workspace_url=raw.get("workspace_url"),
                    challenge_token=raw.get("challenge_token"),
                    time_limit_seconds=float(raw.get("time_limit_seconds") or 5.0),
                    memory_limit_mb=int(raw.get("memory_limit_mb") or 128),
                ),
                response_schema=ResponseSchema(
                    mode="coding_submission",
                    required_fields=self.required_fields,
                    instructions="Implement your solution in the editor and click Submit.",
                ),
                assessment_objective=plan.assessment_objective,
            ),
            server_metadata=ServerQuestionMetadata(
                expected_concepts=list(raw.get("expected_concepts") or ["correctness", "edge cases"]),
                hidden_test_cases=list(raw.get("hidden_tests") or []),
                internal_generation_instructions=plan.generation_instructions,
            ),
        )

    def validate_record(self, record: GeneratedQuestionRecord, presented_questions: List[str]) -> Tuple[bool, str]:
        content = record.candidate_payload.question_content
        if not isinstance(content, PracticalCodingContent):
            return False, "Mismatched content type for practical_coding flavor."
        if not content.problem_title or len(content.problem_statement.strip()) < 10:
            return False, "Practical coding requires problem_title and problem_statement."
        if not content.function_name:
            return False, "Practical coding requires function_name."
        return True, "Valid"

    def build_fallback_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
    ) -> GeneratedQuestionRecord:
        return self.parse_generated_record(
            session_id=session_id,
            skill=skill,
            subskill=subskill,
            plan=plan,
            raw={
                "problem_title": "Two Sum Indices",
                "problem_statement": "Write a function two_sum(nums, target) that returns indices [i, j] (i < j) such that nums[i] + nums[j] == target, or [] if none exist.",
                "function_name": "two_sum",
                "starter_code": "def two_sum(nums, target):\n    pass\n",
                "constraints": ["2 <= len(nums) <= 10^4"],
                "sample_tests": [{"args": [[2, 7, 11, 15], 9], "expected": [0, 1], "is_hidden": False}],
                "hidden_tests": [{"args": [[1, 2, 3], 10], "expected": [], "is_hidden": True}],
                "expected_concepts": ["hash map", "O(n) lookup"],
            },
        )


class ScenarioBasedStrategy(QuestionFlavorStrategy):
    flavor: QuestionFlavorEnum = "scenario_based"
    response_mode: ResponseModeEnum = "voice"
    required_fields = ["transcript"]

    def build_generation_prompt(
        self,
        *,
        plan: QuestionPlanDecision,
        skill: str,
        subskill: Optional[str],
        previously_asked: List[str],
        concepts_explored: List[str],
        db_few_shot_prompt: str = "",
    ) -> str:
        return f"""Generate ONE scenario-based technical interview question (candidate responds via voice).
- Skill: {skill} ({subskill or skill})
- Topic: {plan.topic}
- Difficulty: {plan.difficulty}
- Assessment Objective: {plan.assessment_objective}
- Previously Asked: {previously_asked or 'None'}

Constraints:
1. Provide a concise real-world engineering scenario (1-2 sentences) and a clear question (under 35 words).
2. Output strictly valid JSON:
{{
  "scenario_context": "Production scenario description.",
  "prompt_text": "How would you diagnose and resolve this?",
  "spoken_prompt": "Spoken version combining scenario and question.",
  "expected_concepts": ["concept1", "concept2"],
  "evaluation_rubric": ["Diagnostic step", "Mitigation strategy"]
}}"""

    def parse_generated_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
        raw: Dict[str, Any],
    ) -> GeneratedQuestionRecord:
        ctx = str(raw.get("scenario_context") or "").strip()
        prompt_text = str(raw.get("prompt_text") or "").strip()
        spoken = str(raw.get("spoken_prompt") or f"{ctx} {prompt_text}".strip()).strip()
        return GeneratedQuestionRecord(
            candidate_payload=CandidateQuestionPayload(
                question_id=self._new_question_id(skill),
                session_id=session_id,
                flavor="scenario_based",
                skill=skill,
                subskill=subskill,
                topic=plan.topic,
                difficulty=plan.difficulty,
                question_content=ScenarioBasedContent(
                    scenario_context=ctx,
                    prompt_text=prompt_text,
                    spoken_prompt=spoken,
                ),
                response_schema=ResponseSchema(
                    mode="voice",
                    required_fields=self.required_fields,
                    instructions="Respond verbally with your architectural/debugging approach.",
                ),
                assessment_objective=plan.assessment_objective,
            ),
            server_metadata=ServerQuestionMetadata(
                expected_concepts=list(raw.get("expected_concepts") or [plan.topic]),
                evaluation_rubric=list(raw.get("evaluation_rubric") or ["Structured diagnosis", "Trade-off awareness"]),
                internal_generation_instructions=plan.generation_instructions,
            ),
        )

    def validate_record(self, record: GeneratedQuestionRecord, presented_questions: List[str]) -> Tuple[bool, str]:
        content = record.candidate_payload.question_content
        if not isinstance(content, ScenarioBasedContent):
            return False, "Mismatched content type for scenario_based flavor."
        if len(content.scenario_context.strip()) < 10 or len(content.prompt_text.strip()) < 10:
            return False, "Scenario-based question requires both scenario_context and prompt_text."
        if _is_duplicate(content.prompt_text, presented_questions):
            return False, "Duplicate scenario-based question."
        return True, "Valid"

    def build_fallback_record(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str],
        plan: QuestionPlanDecision,
    ) -> GeneratedQuestionRecord:
        return self.parse_generated_record(
            session_id=session_id,
            skill=skill,
            subskill=subskill,
            plan=plan,
            raw={
                "scenario_context": f"A production {skill} service is experiencing latency spikes related to {plan.topic}.",
                "prompt_text": "How would you diagnose the bottleneck and mitigate it safely?",
                "spoken_prompt": f"Suppose a production {skill} service hits latency spikes around {plan.topic}. How would you diagnose and mitigate it?",
                "expected_concepts": ["profiling", "root cause isolation", "safe mitigation"],
                "evaluation_rubric": ["Diagnostic workflow", "Risk mitigation"],
            },
        )


STRATEGY_REGISTRY: Dict[QuestionFlavorEnum, QuestionFlavorStrategy] = {
    "conceptual": ConceptualStrategy(),
    "mcq": MCQStrategy(),
    "msq": MSQStrategy(),
    "output_prediction": OutputPredictionStrategy(),
    "debugging": DebuggingStrategy(),
    "practical_coding": PracticalCodingStrategy(),
    "scenario_based": ScenarioBasedStrategy(),
}


class FlavorQuestionValidator:
    """Routes validation to the appropriate flavor strategy without mutating canonical payloads."""

    @staticmethod
    def validate(record: GeneratedQuestionRecord, presented_questions: List[str]) -> Tuple[bool, str]:
        strategy = STRATEGY_REGISTRY.get(record.candidate_payload.flavor)
        if not strategy:
            return False, f"Unsupported flavor '{record.candidate_payload.flavor}'."
        return strategy.validate_record(record, presented_questions)
