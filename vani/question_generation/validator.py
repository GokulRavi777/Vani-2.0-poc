"""Validation helpers for generated primary, follow-up, and coding questions."""

from typing import List, Tuple
from vani.llm.flavor_strategies import FlavorQuestionValidator
from vani.llm.question_generator import QuestionValidator
from vani.schemas.question_contracts import GeneratedQuestionRecord


class GenerationValidator:
    """Validates generated questions against flavor, duplicate, and speech rules."""

    @staticmethod
    def validate_structured_record(
        record: GeneratedQuestionRecord,
        presented_texts: List[str],
    ) -> Tuple[bool, str]:
        return FlavorQuestionValidator.validate(record, presented_texts)

    @staticmethod
    def validate_follow_up_text(
        question_text: str,
        skill: str,
        presented_texts: List[str],
        max_words: int = 65,
    ) -> Tuple[bool, str]:
        return QuestionValidator.validate_question(
            question_text,
            skill=skill,
            presented_questions=presented_texts,
            max_words=max_words,
        )

    @staticmethod
    def clean_for_speech(text: str) -> str:
        return QuestionValidator.clean_for_speech(text)
