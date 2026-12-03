"""Core QuestionGenerator dispatcher over PRIMARY, FOLLOW_UP, and CODING strategies."""

from typing import Dict, Optional
from vani.question_generation.exceptions import QuestionGenerationError
from vani.question_generation.providers import CodingQuestionProvider, LLMQuestionProvider
from vani.question_generation.schemas import (
    GenerationQuestionType,
    QuestionGenerationRequest,
    QuestionGenerationResponse,
)
from vani.question_generation.strategies import (
    BaseGenerationStrategy,
    CodingQuestionStrategy,
    FollowUpQuestionStrategy,
    PrimaryQuestionStrategy,
)


class QuestionGeneratorCore:
    """Stateless question generation orchestrator decoupled from LangGraph."""

    def __init__(
        self,
        llm_provider: Optional[LLMQuestionProvider] = None,
        coding_provider: Optional[CodingQuestionProvider] = None,
    ) -> None:
        self.llm_provider = llm_provider or LLMQuestionProvider()
        self.coding_provider = coding_provider or CodingQuestionProvider()
        self._strategies: Dict[GenerationQuestionType, BaseGenerationStrategy] = {
            "PRIMARY": PrimaryQuestionStrategy(self.llm_provider),
            "FOLLOW_UP": FollowUpQuestionStrategy(self.llm_provider),
            "CODING": CodingQuestionStrategy(self.coding_provider),
        }

    async def generate(self, request: QuestionGenerationRequest) -> QuestionGenerationResponse:
        strategy = self._strategies.get(request.question_type)
        if not strategy:
            raise QuestionGenerationError(f"Unsupported question_type '{request.question_type}'.")
        return await strategy.generate(request)
