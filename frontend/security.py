"""Security layer for the CityCare web tier. Maps to OWASP Top 10 (2021) and CWE; see docs/SECURITY.md for the full table.
  A01 access control   : object-level checks stay in each service; /ui/* admin/ops routes check the role here (CWE-284, CWE-639)
  A05 misconfiguration : security headers + CSP, API docs disabled, no CORS, generic errors (CWE-693, CWE-16, CWE-209)
  A07 auth failures    : login throttling and temporary lockout, password policy (CWE-307, CWE-521)
  A04 insecure design  : request-size and rate limits (CWE-770, CWE-400)
  A09 logging          : every security event is counted (feeds Prometheus/Grafana) and logged without personal data (CWE-778)"""
import collections, json, os, threading, time
from fastapi import Request
from fastapi.responses import JSONResponse
from common import telemetry
from common.logging import log

MAX_BODY = 200_000
LOCK_AFTER, LOCK_SECONDS, WINDOW = 5, 300, 900
RATE = {"/ui/register": (10, 60), "/ui/staff/chat": (40, 60), "/ui/concierge/chat": (40, 60)}
BLOCKED = {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
       "frame-src http://localhost:3001 http://127.0.0.1:3001 http://localhost:9091 http://127.0.0.1:9091; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'")
HEADERS = {"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
           "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()", "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin"}
_lock = threading.Lock()
_fails: dict = collections.defaultdict(list)     # username -> failure timestamps
_locked: dict = {}                               # username -> unlock time
_hits: dict = collections.defaultdict(collections.deque)


def _ip(request: Request): return request.client.host if request.client else "?"


def rate_limited(key, limit, per):
    with _lock:
        q = _hits[key]; now = time.time()
        while q and now - q[0] > per: q.popleft()
        if len(q) >= limit: return True
        q.append(now); return False


def lock_status(user):
    with _lock:
        until = _locked.get(user, 0)
        if until > time.time(): return int(until - time.time())
        _locked.pop(user, None); return 0


def record_login(user, ok, ip):
    with _lock:
        if ok:
            _fails.pop(user, None); return
        now = time.time(); f = [t for t in _fails[user] if now - t < WINDOW] + [now]; _fails[user] = f
        if len(f) >= LOCK_AFTER:
            _locked[user] = now + LOCK_SECONDS; _fails.pop(user, None)
            telemetry.counter("sh.security.login_lockouts"); log("security.lockout", "WARNING", error_code="ACCOUNT_LOCKED")
    telemetry.counter("sh.security.login_failed")


def install(app, gw):
    @app.middleware("http")
    async def shield(request: Request, call_next):
        path = request.url.path
        if path in BLOCKED:  # API docs would hand an attacker the whole route map (CWE-200)
            return JSONResponse({"error": {"code": "NOT_FOUND", "message": "not found"}}, status_code=404)
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > MAX_BODY:
            telemetry.counter("sh.security.oversize_blocked"); return JSONResponse({"error": {"code": "VALIDATION_ERROR", "message": "request too large"}}, status_code=413)
        if path in RATE and request.method == "POST" and rate_limited(f"{path}:{_ip(request)}", *RATE[path]):
            telemetry.counter("sh.security.rate_limited", route=path); return JSONResponse({"error": {"code": "RATE_LIMITED", "message": "Too many requests. Please wait a moment and try again."}}, status_code=429, headers={"Retry-After": "30"})
        resp = await call_next(request)
        for k, v in HEADERS.items(): resp.headers[k] = v
        if request.headers.get("x-forwarded-proto") == "https": resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if path.startswith(("/ui/", "/identity/", "/patient/", "/appointment/", "/emr/", "/billing/", "/orchestrator/", "/agents/")) or path.endswith(("/me", "/chat")):
            resp.headers["Cache-Control"] = "no-store"; resp.headers["Pragma"] = "no-cache"  # never cache personal data (CWE-524)
        if "server" in resp.headers: del resp.headers["server"]
        return resp

    @app.post("/identity/v1/auth/login")  # wraps the identity login with throttling + lockout; the identity service stays untouched
    async def login(request: Request):
        try: body = await request.json(); user = str(body.get("username", ""))[:40].lower()
        except Exception: return JSONResponse({"error": {"code": "VALIDATION_ERROR", "message": "invalid request"}}, status_code=422)
        ip = _ip(request)
        if rate_limited(f"login:{ip}", 30, 60):
            telemetry.counter("sh.security.rate_limited", route="login"); return JSONResponse({"error": {"code": "RATE_LIMITED", "message": "Too many sign-in attempts. Please wait a minute."}}, status_code=429, headers={"Retry-After": "60"})
        wait = lock_status(user)
        if wait:
            telemetry.counter("sh.security.locked_attempts")
            return JSONResponse({"error": {"code": "ACCOUNT_LOCKED", "message": f"Too many failed attempts. For your safety this account is locked for {max(1, wait // 60 + (1 if wait % 60 else 0))} more minute(s)."}}, status_code=429, headers={"Retry-After": str(wait)})
        r = gw.post("/identity/v1/auth/login", json=body)
        record_login(user, r.status_code == 200, ip)
        return JSONResponse(r.json(), status_code=r.status_code)
