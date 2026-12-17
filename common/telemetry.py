"""Telemetry: spans + the custom metric catalogue of spec 7.3.
Metrics are kept in an in-process registry (exposed at /metrics, used by tests and the Operations Agent)
and mirrored to OpenTelemetry / Azure Monitor when APPLICATIONINSIGHTS_CONNECTION_STRING is set."""
import contextlib, threading, time, uuid
from common.config import env
from common.logging import trace_id

FORBIDDEN_DIMS = {"name", "phone", "email", "patient_id", "patient", "notes", "address", "prompt"}
_lock = threading.Lock()
_values: dict = {}
_otel = {"meter": None, "tracer": None, "inst": {}}


def setup_telemetry(service: str) -> None:
    cs = env("APPLICATIONINSIGHTS_CONNECTION_STRING")
    env_name = env("OTEL_SERVICE_NAME") or service
    import os; os.environ.setdefault("OTEL_SERVICE_NAME", env_name)  # cloud role name
    try:
        from opentelemetry import metrics, trace
        if cs:
            from azure.monitor.opentelemetry import configure_azure_monitor
            configure_azure_monitor(connection_string=cs)
        _otel["meter"], _otel["tracer"] = metrics.get_meter("smarthospital"), trace.get_tracer("smarthospital")
    except Exception:  # telemetry must never break a service
        pass


def _clean(dims: dict) -> tuple:
    return tuple(sorted((k, str(v)) for k, v in dims.items() if k not in FORBIDDEN_DIMS))


def _mirror(kind, name, value, dims):
    m = _otel["meter"]
    if not m:
        return
    try:
        key = (kind, name)
        if key not in _otel["inst"]:
            _otel["inst"][key] = {"counter": m.create_counter, "histogram": m.create_histogram,
                                  "gauge": m.create_gauge}[kind](name) if kind != "gauge" or hasattr(m, "create_gauge") else None
        inst = _otel["inst"][key]
        if inst is not None:
            (inst.add if kind == "counter" else inst.record if kind == "histogram" else inst.set)(value, dict(dims))
    except Exception:
        pass


def counter(name: str, value: float = 1, **dims) -> None:
    d = _clean(dims)
    with _lock:
        _values[(name, d)] = _values.get((name, d), 0) + value
    _mirror("counter", name, value, d)


def histogram(name: str, value: float, **dims) -> None:
    d = _clean(dims)
    with _lock:
        _values.setdefault((name, d), []).append(value)
    _mirror("histogram", name, value, d)


def gauge(name: str, value: float, **dims) -> None:
    d = _clean(dims)
    with _lock:
        _values[(name, d)] = value
    _mirror("gauge", name, value, d)


def get(name: str, **dims):
    return _values.get((name, _clean(dims)))


def total(name: str, **dims) -> float:
    """Sum of a counter across all dimension sets matching the given dims."""
    want = dict(_clean(dims))
    with _lock:
        return sum(v for (n, d), v in _values.items()
                   if n == name and not isinstance(v, list) and all(dict(d).get(k) == x for k, x in want.items()))


def snapshot() -> list[dict]:
    with _lock:
        out = []
        for (n, d), v in _values.items():
            out.append({"metric": n, "dims": dict(d),
                        "value": ({"count": len(v), "sum": round(sum(v), 2), "max": max(v)} if isinstance(v, list) else v)})
        return out


def reset() -> None:
    with _lock:
        _values.clear()


SPANS: list[dict] = []  # lightweight record so tests can assert one trace covers many hops


@contextlib.contextmanager
def span(name: str, **attrs):
    attrs = {k: v for k, v in attrs.items() if k not in FORBIDDEN_DIMS}
    if not trace_id.get():
        trace_id.set(uuid.uuid4().hex)
    t0 = time.time()
    cm = _otel["tracer"].start_as_current_span(name, attributes=attrs) if _otel["tracer"] else contextlib.nullcontext()
    with cm:
        try:
            yield
        finally:
            SPANS.append({"name": name, "trace_id": trace_id.get(), "ms": round((time.time() - t0) * 1000, 1), **attrs})
            del SPANS[:-3000]


def traceparent() -> str:
    t = trace_id.get() or uuid.uuid4().hex
    return f"00-{t}-{uuid.uuid4().hex[:16]}-01"


def trace_from(tp: str | None) -> None:
    if tp and tp.count("-") == 3:
        trace_id.set(tp.split("-")[1])
