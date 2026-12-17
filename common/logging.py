"""Structured JSON logs (spec 7.4). Only allow-listed fields are emitted -> no PII can leak by accident."""
import collections, contextvars, datetime, hashlib, hmac, json, logging, sys, uuid
from common.config import env, hmac_key

correlation_id = contextvars.ContextVar("correlation_id", default=None)
trace_id = contextvars.ContextVar("trace_id", default=None)
current_service = contextvars.ContextVar("current_service", default=None)
LOG_BUFFER: collections.deque = collections.deque(maxlen=5000)  # also used by privacy tests
ALLOWED = {"patient_ref", "user_role", "operation", "duration_ms", "status", "error_code",
           "exception", "audit", "event_type", "event_id", "agent", "tool", "rule", "outcome"}
_service = "app"


def new_correlation() -> str:
    return "c-" + uuid.uuid4().hex[:8]


def patient_ref(patient_id: str | None) -> str | None:
    if not patient_id:
        return None
    return "p_" + hmac.new(hmac_key(), patient_id.encode(), hashlib.sha256).hexdigest()[:8]


class JsonFormatter(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        d = {"ts": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
             "level": r.levelname, "service": current_service.get() or _service, "event": r.getMessage(),
             "trace_id": trace_id.get(), "correlation_id": correlation_id.get()}
        for k in ALLOWED:
            v = getattr(r, k, None)
            if v is not None:
                d[k] = v
        return json.dumps(d)


class _Buf(logging.Handler):
    def emit(self, r):
        LOG_BUFFER.append(self.format(r))


def setup_logging(service: str) -> None:
    global _service
    _service = service
    root = logging.getLogger("sh")
    root.setLevel(env("LOG_LEVEL", "INFO"))
    if not any(getattr(h, "_sh", False) for h in root.handlers):
        for h in ([_Buf()] if env('LOG_STDOUT', 'on') == 'off' else [logging.StreamHandler(sys.stdout), _Buf()]):
            h.setFormatter(JsonFormatter()); h._sh = True; root.addHandler(h)
        root.propagate = False


def log(event: str, level: str = "INFO", **fields) -> None:
    logging.getLogger("sh").log(getattr(logging, level), event, extra=fields)
