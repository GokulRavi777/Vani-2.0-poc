"""Domain exceptions for the VANI 2.0 Question Generation subsystem."""


class QuestionGenerationError(Exception):
    """Base exception for Question Generation Service."""


class SkillConfigurationNotFoundError(QuestionGenerationError):
    """Raised when skill/subskill prompt configuration is missing."""


class ProviderTimeoutError(QuestionGenerationError):
    """Raised when an LLM or external provider times out."""


class ValidationFailedError(QuestionGenerationError):
    """Raised when generated question output fails validation."""
