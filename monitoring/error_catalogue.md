# Error catalogue (spec 7.9) - implemented in `common/errors.py`

| Code | HTTP | Typical cause | Retry | Alert |
|---|---|---|---|---|
| DEP_TIMEOUT / DEP_UNAVAILABLE | 504 / 503 | Downstream service slow or down (circuit breaker open) | Yes, backoff + breaker (GET only) | If sustained |
| DB_ERROR / DB_CONFLICT | 503 / 409 | DB unavailable; concurrent booking of a slot | Connection: yes. Conflict: no, return 409 | If sustained |
| EVENT_PUBLISH_FAILED / EVENT_DEAD_LETTER | 502 / - | Bus unavailable (row stays in the outbox and is retried); poison message | Yes, then dead-letter | Yes |
| AUTH_INVALID / AUTH_FORBIDDEN | 401 / 403 | Bad token; role or patient scope not allowed | No | On spike |
| VALIDATION_ERROR | 422 | Invalid input (the message never echoes the input) | No | No |
| LLM_RATE_LIMIT / LLM_TIMEOUT | 429 / 504 | Model throttled or slow; agents fall back to templates | Yes, backoff | If sustained |
| GUARDRAIL_BLOCKED | 403 / 422 | Safety rule stopped an output or a tool call | No | On spike |
| APPROVAL_EXPIRED | 408 | Human did not approve in time; escalated | Escalate | If sustained |
| CONFIG_ERROR | 500 | Missing configuration or secret | No | Yes (critical) |

Error responses: `{"error": {"code", "message", "correlation_id"}}`.
