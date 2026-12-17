"""Service-to-service REST with timeout, retry+backoff (idempotent GETs) and a circuit breaker (spec 2.3/4.4)."""
import threading, time
import httpx
from common.config import env
from common.errors import AppError
from common.logging import correlation_id

REGISTRY: dict = {}  # name -> ASGI app (in-process mode: tests / single-process dev)
_clients: dict = {}
_breakers: dict = {}
_l = threading.Lock()


def register(name, app):
    REGISTRY[name] = app; _clients.pop(name, None)


def reset():
    REGISTRY.clear(); _clients.clear(); _breakers.clear()


def _client(name):
    with _l:
        if name not in _clients:
            if name in REGISTRY:
                from starlette.testclient import TestClient
                _clients[name] = TestClient(REGISTRY[name], base_url="http://svc")
            else:
                url = env(f"SVC_{name.upper()}_URL")
                if not url:
                    raise AppError("CONFIG_ERROR", f"no URL configured for {name}")
                _clients[name] = httpx.Client(base_url=url)
        return _clients[name]


def call(service: str, method: str, path: str, json=None, token: str | None = None, timeout: float = 3.0, retries: int = 2):
    br = _breakers.setdefault(service, {"fails": 0, "open_until": 0.0})
    if time.time() < br["open_until"]:
        raise AppError("DEP_UNAVAILABLE", f"{service} circuit open")
    from common.telemetry import traceparent
    headers = {"x-correlation-id": correlation_id.get() or "", "traceparent": traceparent()}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    attempts = (retries + 1) if method == "GET" else 1
    last = None
    for i in range(attempts):
        try:
            c = _client(service)
            r = c.request(method, path, json=json, headers=headers) if service in REGISTRY else c.request(method, path, json=json, headers=headers, timeout=timeout)
            if r.status_code >= 500:
                raise httpx.HTTPError(f"{r.status_code}")
            br["fails"] = 0
            return r
        except AppError:
            raise
        except Exception as e:
            last = e
            time.sleep(0.05 * (2 ** i))
    br["fails"] += 1
    if br["fails"] >= 5:
        br["open_until"] = time.time() + 15
    raise AppError("DEP_TIMEOUT" if isinstance(last, httpx.TimeoutException) else "DEP_UNAVAILABLE", f"{service} unavailable")


def ok(r):
    """Pass through downstream 4xx as AppError so callers keep the code (e.g. 409 conflict)."""
    if r.status_code >= 400:
        err = (r.json() or {}).get("error", {}) if r.headers.get("content-type", "").startswith("application/json") else {}
        raise AppError(err.get("code", "VALIDATION_ERROR"), err.get("message", ""), r.status_code)
    return r.json()
