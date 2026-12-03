"""Domain exceptions for the VANI 2.0 Session Service."""


class SessionServiceError(Exception):
    """Base exception for Session Service errors."""


class SessionNotFoundError(SessionServiceError):
    """Raised when an InterviewSession record cannot be found."""


class OptimisticConcurrencyError(SessionServiceError):
    """Raised when expected_version does not match the persisted session version."""


class InvalidQuestionTransitionError(SessionServiceError):
    """Raised when a question lifecycle transition violates allowed transitions."""


class SessionValidationError(SessionServiceError):
    """Raised when a domain invariant (limits, pause, terminal state) is violated."""
