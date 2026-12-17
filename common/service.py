"""Service factory: every microservice is built the same way (spec 3/4.4):
/health, /ready, /v1 API, correlation-id middleware, error format, RED metrics, outbox relay, idempotent consumers."""
import json, time
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from common import client, telemetry
from common.auth import Principal, require_role
from common.errors import AppError, PoisonMessage
from common.events import get_bus, validate_envelope
from common.logging import correlation_id, current_service, log, new_correlation, setup_logging, trace_id
from common.store import Store


class Service:
    def __init__(self, name: str):
        self.name = name
        setup_logging(name); telemetry.setup_telemetry(name)
        self.store = Store(name)
        self.store.on_commit = self.flush
        self.bus = get_bus()
        self.consumers: dict = {}
        self.app = app = FastAPI(title=name, version="1.0.0")
        app.state.store, app.state.service = self.store, self
        self._middleware(); self._errors(); self._base_routes()

    # ---------------- plumbing ----------------
    def _middleware(self):
        @self.app.middleware("http")
        async def correlation(request: Request, call_next):
            cid = request.headers.get("x-correlation-id") or new_correlation()
            correlation_id.set(cid); current_service.set(self.name); trace_id.set(None); telemetry.trace_from(request.headers.get("traceparent"))
            t0 = time.time()
            resp = await call_next(request)
            ms = round((time.time() - t0) * 1000, 1)
            route = request.scope.get("route")
            op = f"{request.method} {route.path if route else request.url.path}"
            telemetry.counter("http.requests", service=self.name, status=str(resp.status_code // 100) + "xx")
            telemetry.histogram("http.duration_ms", ms, service=self.name, operation=op)
            p = getattr(request.state, "principal", None)
            log("http.request", operation=op, duration_ms=ms, status=resp.status_code, user_role=p.role if p else None)
            resp.headers["x-correlation-id"] = cid
            return resp

    def _errors(self):
        def body(code, msg, status):
            return JSONResponse({"error": {"code": code, "message": msg, "correlation_id": correlation_id.get()}}, status_code=status)

        @self.app.exception_handler(AppError)
        async def _app(request, e: AppError):
            if e.status >= 500:
                log("request.failed", "ERROR", error_code=e.code)
            return body(e.code, e.message, e.status)

        @self.app.exception_handler(RequestValidationError)
        async def _val(request, e):  # never echo the input (may be personal data)
            fields = sorted({".".join(map(str, x["loc"][1:])) for x in e.errors()})
            return body("VALIDATION_ERROR", f"invalid fields: {', '.join(fields)}", 422)

        @self.app.exception_handler(Exception)
        async def _any(request, e):
            log("request.failed", "ERROR", error_code="INTERNAL", exception=type(e).__name__)
            return body("INTERNAL", "unexpected error", 500)

    def _base_routes(self):
        @self.app.get("/health")
        def health():
            return {"status": "ok", "service": self.name}

        @self.app.get("/ready")
        def ready():
            try:
                self.store.ping()
            except Exception:
                raise AppError("DEP_UNAVAILABLE", "database not ready")
            return {"status": "ready"}

        @self.app.get("/metrics")
        def metrics(p: Principal = Depends(require_role("sre", "administrator"))):
            return telemetry.snapshot()  # aggregated only, no patient content

        @self.app.post("/internal/events")  # push delivery used by the compose event hub
        def internal_events(envelope: dict):
            fn = self.consumers.get(envelope.get("event_type"))
            if fn:
                fn(envelope, 1)
            return {"ok": True}

    # ---------------- events ----------------
    def flush(self):
        """Outbox relay: publish committed rows. Unsent rows stay 'pending' and are retried on the next flush."""
        for row in self.store.pending_outbox():
            if not self.store.claim_outbox(row["event_id"]):
                continue
            env = json.loads(row["payload"])
            ok = False
            try:
                with telemetry.span("event.publish", event_type=env["event_type"], event_id=env["event_id"]):
                    self.bus.publish(env)
                telemetry.counter("sh.events.published", event_type=env["event_type"], service=self.name)
                ok = True
            except Exception:
                log("event.publish_failed", "ERROR", error_code="EVENT_PUBLISH_FAILED", event_type=env["event_type"])
            self.store.finish_outbox(row["event_id"], ok)

    def consume(self, event_type: str):
        """Register an idempotent consumer: handler(tx, envelope) runs in one tx together with the processed-marker."""
        def deco(handler):
            def wrapper(env, attempt=1):
                validate_envelope(env)
                correlation_id.set(env.get("correlation_id")); telemetry.trace_from(env.get("traceparent"))
                with telemetry.span("event.consume", event_type=env["event_type"], event_id=env["event_id"], delivery_count=attempt):
                    with self.store.begin() as t:
                        if t.seen(env["event_id"]):
                            return  # duplicate delivery
                        handler(t, env)
                        t.mark(env["event_id"])
                    telemetry.counter("sh.events.consumed", event_type=env["event_type"], service=self.name)
            self.consumers[event_type] = wrapper
            self.bus.subscribe(self.name, event_type, wrapper)
            return handler
        return deco

    def register(self):
        client.register(self.name, self.app)
        return self.app
