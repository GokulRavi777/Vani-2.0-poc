"""Explicit question lifecycle transitions and validation rules."""

from typing import Dict, Set
from vani.session.exceptions import InvalidQuestionTransitionError

ALLOWED_QUESTION_TRANSITIONS: Dict[str, Set[str]] = {
    "GENERATED": {"ASSIGNED", "GENERATION_FAILED", "ASSIGNMENT_FAILED"},
    "ASSIGNED": {"DELIVERY_PENDING", "DELIVERED", "DELIVERY_FAILED", "ASSIGNMENT_FAILED", "SKIPPED"},
    "DELIVERY_PENDING": {"DELIVERED", "DELIVERY_FAILED", "SKIPPED", "TIMED_OUT"},
    "DELIVERED": {"ANSWERED", "SKIPPED", "TIMED_OUT", "DELIVERED"},
    "ANSWERED": {"ANSWERED"},
    "DELIVERY_FAILED": {"DELIVERY_PENDING", "DELIVERED", "SKIPPED"},
    "SKIPPED": {"DELIVERY_PENDING", "DELIVERED", "ANSWERED", "SKIPPED"},
    "TIMED_OUT": {"TIMED_OUT"},
    "GENERATION_FAILED": {"GENERATION_FAILED"},
    "ASSIGNMENT_FAILED": {"ASSIGNMENT_FAILED"},
}


def validate_question_transition(current_status: str, next_status: str) -> None:
    """Validates that a question lifecycle state transition is permitted."""
    allowed = ALLOWED_QUESTION_TRANSITIONS.get(current_status, set())
    if next_status not in allowed:
        raise InvalidQuestionTransitionError(
            f"Invalid question lifecycle transition: '{current_status}' -> '{next_status}'."
        )
