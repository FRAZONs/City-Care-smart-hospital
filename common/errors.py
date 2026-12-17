"""Error taxonomy (spec 7.9). Every failure carries a code; no personal data in messages."""
STATUS = {
    "DEP_TIMEOUT": 504, "DEP_UNAVAILABLE": 503, "DB_ERROR": 503, "DB_CONFLICT": 409,
    "EVENT_PUBLISH_FAILED": 502, "EVENT_DEAD_LETTER": 500, "AUTH_INVALID": 401,
    "AUTH_FORBIDDEN": 403, "VALIDATION_ERROR": 422, "NOT_FOUND": 404, "LLM_RATE_LIMIT": 429,
    "LLM_TIMEOUT": 504, "GUARDRAIL_BLOCKED": 422, "APPROVAL_EXPIRED": 408, "CONFIG_ERROR": 500,
    "INTERNAL": 500,
}


class AppError(Exception):
    def __init__(self, code: str, message: str = "", status: int | None = None):
        self.code, self.message = code, message or code
        self.status = status or STATUS.get(code, 500)
        super().__init__(f"{code}: {self.message}")


class PoisonMessage(Exception):
    """Malformed event: goes straight to the dead-letter queue, no retries."""
