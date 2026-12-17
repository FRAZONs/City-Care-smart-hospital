"""JWT auth + role/patient-scope checks (spec 6.2/6.3). Deny by default; every denial is logged, counted and audited."""
import base64, hashlib, hmac, json, time
from dataclasses import dataclass
from fastapi import Header, Request
from common import telemetry
from common.config import jwt_secret
from common.errors import AppError
from common.logging import log, patient_ref

ISSUER = "smarthospital-identity"
STAFF_ROLES = {"receptionist", "doctor", "nurse", "lab_technician", "pharmacist", "billing_officer", "administrator"}


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def create_token(sub: str, role: str, patient_id: str | None = None, staff_id: str | None = None, ttl: int = 900) -> str:
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps({"iss": ISSUER, "sub": sub, "role": role, "patient_id": patient_id,
                            "staff_id": staff_id, "exp": int(time.time()) + ttl}).encode())
    sig = _b64(hmac.new(jwt_secret().encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"


@dataclass
class Principal:
    sub: str
    role: str
    patient_id: str | None = None
    staff_id: str | None = None

    def can_access_patient(self, pid: str) -> bool:
        return self.patient_id == pid if self.role == "patient" else self.role in STAFF_ROLES


def decode_token(token: str) -> Principal:
    try:
        head, body, sig = token.split(".")
        good = _b64(hmac.new(jwt_secret().encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good):
            raise ValueError("signature")
        c = json.loads(_unb64(body))
        if c["exp"] < time.time() or c.get("iss") != ISSUER:
            raise ValueError("expired")
        return Principal(c["sub"], c["role"], c.get("patient_id"), c.get("staff_id"))
    except Exception:
        raise AppError("AUTH_INVALID", "invalid or expired token")


def _deny(request: Request, code: str, reason: str, role: str | None = None):
    svc = request.app.title
    telemetry.counter("sh.auth.failures", reason=reason, service=svc)
    log("access.denied", "WARNING", user_role=role, error_code=code, operation=f"{request.method} {request.url.path}")
    store = getattr(request.app.state, "store", None)
    if store and role:
        store.audit(role, role, "access.denied", request.url.path, reason)
    raise AppError(code, "access denied" if code == "AUTH_FORBIDDEN" else "invalid or missing token")


def require_role(*roles: str):
    def dep(request: Request, authorization: str | None = Header(None)) -> Principal:
        if not authorization or not authorization.lower().startswith("bearer "):
            _deny(request, "AUTH_INVALID", "missing_token")
        try:
            p = decode_token(authorization.split(" ", 1)[1])
        except AppError:
            _deny(request, "AUTH_INVALID", "bad_token")
        if roles and p.role not in roles:
            _deny(request, "AUTH_FORBIDDEN", "role", p.role)
        request.state.principal = p
        return p
    return dep


def check_patient_scope(request: Request, p: Principal, patient_id: str) -> None:
    if not p.can_access_patient(patient_id):
        _deny(request, "AUTH_FORBIDDEN", "patient_scope", p.role)


def token_of(request: Request) -> str | None:
    a = request.headers.get("authorization", "")
    return a.split(" ", 1)[1] if a.lower().startswith("bearer ") else None
