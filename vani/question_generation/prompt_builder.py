"""Prompt construction facade for the Question Generation subsystem."""

from typing import Any, Dict, List, Optional
from vani.llm.prompt_builder import prompt_builder as _legacy_prompt_builder
from vani.llm.flavor_strategies import STRATEGY_REGISTRY
from vani.llm.question_planner import QuestionPlanDecision


class QuestionPromptBuilder:
    """Builds prompts for primary flavor generation and adaptive follow-ups."""

    @staticmethod
    def build_flavor_prompt(
        *,
        plan: QuestionPlanDecision,
        skill: str,
        subskill: Optional[str],
        previously_asked: List[str],
        concepts_explored: List[str],
        db_few_shot_prompt: str = "",
    ) -> str:
        strategy = STRATEGY_REGISTRY.get(plan.selected_flavor) or STRATEGY_REGISTRY["conceptual"]
        return strategy.build_generation_prompt(
            plan=plan,
            skill=skill,
            subskill=subskill,
            previously_asked=previously_asked,
            concepts_explored=concepts_explored,
            db_few_shot_prompt=db_few_shot_prompt,
        )

    @staticmethod
    def build_follow_up_prompt(
        *,
        skill: str,
        primary_question: str,
        candidate_answer: str,
        concepts_identified: List[str],
        missing_concepts: List[str],
        concepts_already_explored: List[str],
        follow_up_history: List[Dict[str, Any]],
        remaining_follow_up_allowance: int,
        follow_up_type: str = "follow_up",
    ) -> str:
        return _legacy_prompt_builder.build_follow_up_prompt(
            skill=skill,
            primary_question=primary_question,
            candidate_answer=candidate_answer,
            concepts_identified=concepts_identified,
            missing_concepts=missing_concepts,
            concepts_already_explored=concepts_already_explored,
            follow_up_history=follow_up_history,
            remaining_follow_up_allowance=remaining_follow_up_allowance,
            follow_up_type=follow_up_type,
        )
