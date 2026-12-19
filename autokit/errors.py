"""Error taxonomy: callers decide retry vs dead-letter vs reject based on type."""


class AutomationError(Exception):
    """Base class for all autokit errors."""


class TransientError(AutomationError):
    """Temporary failure (timeout, 429, 5xx). Safe to retry."""


class PermanentError(AutomationError):
    """Will not succeed on retry (4xx, bad credentials). Send to dead-letter queue."""


class ValidationError(AutomationError):
    """Input data is invalid. Reject to the caller; do not retry."""

    def __init__(self, message, fields=None):
        super().__init__(message)
        self.fields = fields or {}
