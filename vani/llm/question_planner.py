"""
Dynamic Question Planner for VANI 2.0.

Recommends the next question flavor and assessment approach via Gemini,
then validates and enforces deterministic constraints in Python application logic.
"""

import logging
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field

from vani.llm.model import model_service
from vani.schemas.question_contracts import QuestionFlavorEnum, ResponseModeEnum

logger = logging.getLogger("vani.question_planner")

SUPPORTED_FLAVORS: Tuple[QuestionFlavorEnum, ...] = (
    "conceptual",
    "mcq",
    "msq",
    "output_prediction",
    "debugging",
    "practical_coding",
    "scenario_based",
)

FLAVOR_TO_RESPONSE_MODE: Dict[QuestionFlavorEnum, ResponseModeEnum] = {
    "conceptual": "voice",
    "mcq": "single_choice",
    "msq": "multiple_choice",
    "output_prediction": "text_output",
    "debugging": "voice",
    "practical_coding": "coding_submission",
    "scenario_based": "voice",
}


class QuestionPlanDecision(BaseModel):
    """Structured output contract for the Dynamic Question Planner."""

    selected_flavor: QuestionFlavorEnum
    assessment_objective: str
    topic: str
    difficulty: str
    generation_instructions: str = ""
    expected_response_format: ResponseModeEnum = "voice"
    rationale: str = ""


class QuestionPlanner:
    """Recommends question flavors via LLM and enforces deterministic constraints."""

    @staticmethod
    def build_planner_prompt(
        *,
        skill: str,
        subskill: Optional[str],
        deterministic_topic: str,
        available_topics: List[str],
        difficulty: str,
        previously_asked_questions: List[str],
        previously_used_flavors: List[str],
        concepts_explored: List[str],
        previous_performance_summary: str,
        remaining_primary_allowance: int,
        allowed_flavors: List[str],
    ) -> str:
        return f"""You are the Question Planner for VANI 2.0, a live technical interview system.
Select the best question flavor and assessment objective for the NEXT primary question.

INTERVIEW CONTEXT:
- Skill: {skill}
- Sub-Skill: {subskill or skill}
- Assigned Topic (fixed): {deterministic_topic}
- Available Syllabus Topics: {available_topics}
- Target Difficulty: {difficulty}
- Remaining Primary Question Slots: {remaining_primary_allowance}
- Previously Asked Questions: {previously_asked_questions or 'None'}
- Previously Used Flavors: {previously_used_flavors or 'None'}
- Concepts Already Explored: {concepts_explored or 'None'}
- Candidate Previous Performance: {previous_performance_summary or 'No prior answers yet'}
- Allowed Flavors for this Slot: {allowed_flavors}

FLAVOR INTERACTION MODES:
- conceptual: Open-ended conceptual question (voice response)
- mcq: Single-select multiple choice question (single_choice)
- msq: Multi-select multiple choice question (multiple_choice)
- output_prediction: Short code snippet where candidate predicts exact output (text_output)
- debugging: Buggy code snippet where candidate diagnoses the bug via voice (voice)
- practical_coding: Interactive coding problem in Monaco editor (coding_submission)
- scenario_based: Real-world engineering/production scenario (voice)

RULES:
1. Choose ONE flavor from {allowed_flavors}. Prefer variety compared to Previously Used Flavors.
2. Keep the assigned topic '{deterministic_topic}' and difficulty '{difficulty}'.
3. Define a clear, measurable assessment_objective and concise generation_instructions.
4. Output strictly valid JSON:
{{
  "selected_flavor": "<one of {allowed_flavors}>",
  "assessment_objective": "What technical competency this question verifies",
  "topic": "{deterministic_topic}",
  "difficulty": "{difficulty}",
  "generation_instructions": "Specific guidance for the question generator",
  "expected_response_format": "voice | single_choice | multiple_choice | text_output | coding_submission",
  "rationale": "Brief reason for selecting this flavor"
}}"""

    @staticmethod
    def validate_and_enforce(
        raw_decision: Dict[str, Any],
        *,
        deterministic_topic: str,
        deterministic_difficulty: str,
        previously_used_flavors: List[str],
        remaining_primary_allowance: int,
        allowed_flavors: Optional[List[QuestionFlavorEnum]] = None,
        is_final_coding_slot: bool = False,
    ) -> QuestionPlanDecision:
        """Deterministically validates LLM recommendation and enforces session/slot constraints."""
        if remaining_primary_allowance <= 0:
            raise ValueError("Cannot plan a new primary question when remaining_primary_allowance <= 0.")

        permitted: List[QuestionFlavorEnum] = list(allowed_flavors or SUPPORTED_FLAVORS)
        if not permitted:
            permitted = ["conceptual"]

        candidate_flavor = str(raw_decision.get("selected_flavor") or "").strip().lower()

        if is_final_coding_slot and "practical_coding" in permitted:
            selected_flavor: QuestionFlavorEnum = "practical_coding"
        elif candidate_flavor in permitted:
            selected_flavor = candidate_flavor  # type: ignore[assignment]
        else:
            # Deterministic fallback: pick first unused permitted flavor, else conceptual/first permitted
            unused = [f for f in permitted if f not in previously_used_flavors]
            if unused:
                selected_flavor = unused[0]
            elif "conceptual" in permitted:
                selected_flavor = "conceptual"
            else:
                selected_flavor = permitted[0]

        expected_mode = FLAVOR_TO_RESPONSE_MODE[selected_flavor]
        objective = str(raw_decision.get("assessment_objective") or "").strip()
        if not objective:
            objective = f"Assess candidate understanding of {deterministic_topic} at {deterministic_difficulty} level."

        instructions = str(raw_decision.get("generation_instructions") or "").strip()
        rationale = str(raw_decision.get("rationale") or "").strip()

        return QuestionPlanDecision(
            selected_flavor=selected_flavor,
            assessment_objective=objective,
            topic=deterministic_topic,
            difficulty=deterministic_difficulty,
            generation_instructions=instructions,
            expected_response_format=expected_mode,
            rationale=rationale,
        )

    async def plan_next_question(
        self,
        *,
        skill: str,
        subskill: Optional[str],
        deterministic_topic: str,
        available_topics: List[str],
        difficulty: str,
        previously_asked_questions: List[str],
        previously_used_flavors: List[str],
        concepts_explored: List[str],
        previous_performance_summary: str,
        remaining_primary_allowance: int,
        allowed_flavors: Optional[List[QuestionFlavorEnum]] = None,
        is_final_coding_slot: bool = False,
    ) -> QuestionPlanDecision:
        """Plans the next primary question flavor using Gemini with deterministic validation."""
        if remaining_primary_allowance <= 0:
            raise ValueError("Remaining primary question allowance exhausted.")

        permitted: List[QuestionFlavorEnum] = list(allowed_flavors or SUPPORTED_FLAVORS)

        # Deterministic fast-path when slot is reserved for practical_coding
        if is_final_coding_slot and "practical_coding" in permitted:
            return self.validate_and_enforce(
                {
                    "selected_flavor": "practical_coding",
                    "assessment_objective": f"Evaluate practical implementation ability in {skill} on {deterministic_topic}.",
                    "generation_instructions": f"Create a focused {difficulty} coding exercise.",
                    "rationale": "Final primary slot reserved for practical coding assessment.",
                },
                deterministic_topic=deterministic_topic,
                deterministic_difficulty=difficulty,
                previously_used_flavors=previously_used_flavors,
                remaining_primary_allowance=remaining_primary_allowance,
                allowed_flavors=permitted,
                is_final_coding_slot=True,
            )

        prompt = self.build_planner_prompt(
            skill=skill,
            subskill=subskill,
            deterministic_topic=deterministic_topic,
            available_topics=available_topics,
            difficulty=difficulty,
            previously_asked_questions=previously_asked_questions,
            previously_used_flavors=previously_used_flavors,
            concepts_explored=concepts_explored,
            previous_performance_summary=previous_performance_summary,
            remaining_primary_allowance=remaining_primary_allowance,
            allowed_flavors=[str(f) for f in permitted],
        )

        try:
            raw = await model_service.invoke_json(
                prompt,
                system_prompt="You are VANI's interview question planner. Respond only with valid JSON.",
            )
            if not isinstance(raw, dict) or raw.get("error"):
                raw = {}
        except Exception as exc:
            logger.warning("QuestionPlanner LLM call failed (%s); using deterministic fallback.", exc)
            raw = {}

        return self.validate_and_enforce(
            raw,
            deterministic_topic=deterministic_topic,
            deterministic_difficulty=difficulty,
            previously_used_flavors=previously_used_flavors,
            remaining_primary_allowance=remaining_primary_allowance,
            allowed_flavors=permitted,
            is_final_coding_slot=is_final_coding_slot,
        )


question_planner = QuestionPlanner()
