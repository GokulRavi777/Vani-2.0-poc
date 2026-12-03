"""Provider abstractions for LLM-based and Coding Platform question retrieval."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from vani.llm.model import model_service
from vani.llm.question_planner import QuestionPlanDecision, question_planner
from vani.mcp.client import mcp_client
from vani.schemas.question_contracts import QuestionFlavorEnum


class QuestionProvider(ABC):
    """Base provider interface for external question generation backends."""

    provider_name: str

    @abstractmethod
    async def health_metadata(self) -> Dict[str, Any]:
        """Returns provider metadata for observability."""


class LLMQuestionProvider(QuestionProvider):
    """Gemini-backed provider for planning, primary flavors, and follow-up generation."""

    provider_name = "gemini"

    async def health_metadata(self) -> Dict[str, Any]:
        return {"provider": self.provider_name, "model": model_service.model_name}

    async def plan_flavor(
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
    ) -> QuestionPlanDecision:
        return await question_planner.plan_next_question(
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
            allowed_flavors=allowed_flavors,
        )

    async def invoke_json(self, prompt: str, system_prompt: Optional[str] = None) -> Dict[str, Any]:
        return await model_service.invoke_json(prompt, system_prompt=system_prompt)


class CodingQuestionProvider(QuestionProvider):
    """Adapter for the external Coding Platform MCP (with offline fallback)."""

    provider_name = "coding_platform_mcp"

    async def health_metadata(self) -> Dict[str, Any]:
        return {"provider": self.provider_name}

    async def fetch_coding_challenge(
        self,
        *,
        session_id: str,
        skill: str,
        subskill: Optional[str] = None,
    ) -> Dict[str, Any]:
        return await mcp_client.aget_coding_question(
            session_id=session_id,
            skill=skill,
            sub_skill=subskill,
        )
