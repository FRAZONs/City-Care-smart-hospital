"""API gateway (stand-in for Azure API Management): routing, JWT validation, rate limiting, request-size limit,
correlation-id/traceparent propagation. Only this service is exposed publicly; business services use internal ingress.
In Azure the same policies are configured in API Management (infra/apim-policy.xml)."""
import collections, json, time
from fastapi import Request
from fastapi.responses import JSONResponse, Response
from common import telemetry
from common.auth import decode_token
from common.client import call
from common.config import env
from common.errors import AppError
from common.logging import log
from common.service import Service

ROUTES = {"identity", "patient", "doctor_staff", "appointment", "emr", "lab", "pharmacy", "billing", "bed_ward", "notification", "orchestrator", "agents"}
PUBLIC = {("identity", "v1/auth/login")}
MAX_BODY = int(env("GATEWAY_MAX_BODY", "100000"))


def create_app():
    svc = Service("gateway"); app = svc.app
    hits: dict = collections.defaultdict(collections.deque)

    @app.api_route("/{service}/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
    async def proxy(service: str, path: str, request: Request):
        if service not in ROUTES:
            raise AppError("NOT_FOUND", "unknown api", 404)
        body = await request.body()
        if len(body) > MAX_BODY:
            raise AppError("VALIDATION_ERROR", "request too large", 413)
        role = None; sub = request.client.host if request.client else "anon"
        if (service, path) not in PUBLIC:
            auth = request.headers.get("authorization", "")
            try:
                if not auth.lower().startswith("bearer "):
                    raise AppError("AUTH_INVALID", "missing token")
                p = decode_token(auth.split(" ", 1)[1]); role, sub = p.role, p.sub
            except AppError:
                telemetry.counter("sh.auth.failures", reason="gateway_token", service="gateway")
                log("access.denied", "WARNING", error_code="AUTH_INVALID", operation=f"{request.method} /{service}/{path}")
                raise
        win = hits[sub]; t = time.time()
        while win and t - win[0] > 60:
            win.popleft()
        if len(win) >= int(env("GATEWAY_RPM", "600")):
            raise AppError("DEP_UNAVAILABLE", "rate limit exceeded", 429)
        win.append(t)
        qs = ("?" + request.url.query) if request.url.query else ""
        with telemetry.span("gateway.request", route=f"/{service}/{path.split('/')[1] if '/' in path else path}", role=role or "anonymous"):
            r = call(service, request.method, f"/{path}{qs}", json=json.loads(body) if body else None,
                     token=request.headers.get("authorization", "")[7:] or None, timeout=60, retries=2)
        return Response(r.content, status_code=r.status_code, media_type=r.headers.get("content-type", "application/json"))

    return app
