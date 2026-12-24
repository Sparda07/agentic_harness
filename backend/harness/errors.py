"""Error kinds the worker maps to the retry policy in error-handling-workflow.md."""


class HarnessError(Exception):
    kind = "permanent"


class TransientError(HarnessError):
    """Timeout, connection reset, HTTP 5xx: retry with backoff."""
    kind = "transient"


class QuotaError(HarnessError):
    """HTTP 429 or a daily limit: move to the next adapter at once."""
    kind = "quota"


class RefusalError(HarnessError):
    """A provider's safety filter refused the prompt."""
    kind = "refusal"


class ProviderConfigError(HarnessError):
    """Missing or rejected key (HTTP 401/403): skip this adapter, no retries."""
    kind = "permanent"


class PermanentError(HarnessError):
    kind = "permanent"


class InvalidOutput(HarnessError):
    kind = "invalid_output"


class ModelUnavailable(HarnessError):
    """Ollama is not running or the model is missing: the task waits."""
    kind = "wait"

    def __init__(self, reason: str, fix_command: str = ""):
        super().__init__(reason)
        self.reason = reason
        self.fix_command = fix_command
