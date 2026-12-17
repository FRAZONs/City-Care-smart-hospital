import hashlib, os
from fastapi import Depends, Request
from pydantic import BaseModel
from common import telemetry
from common.auth import Principal, create_token, require_role
from common.errors import AppError
from common.service import Service
from data.seed import PASSWORD, USERS

ROLES = {"patient": "own records", "receptionist": "registration, appointments", "doctor": "clinical read/write",
         "nurse": "vitals, beds", "lab_technician": "lab", "pharmacist": "pharmacy", "billing_officer": "billing",
         "administrator": "operations aggregates", "sre": "telemetry only"}


def _hash(pw: str, salt: bytes) -> str:
    return salt.hex() + ":" + hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 60_000).hex()


class Login(BaseModel):
    username: str
    password: str


def create_app():
    svc = Service("identity"); app, store = svc.app, svc.store
    if not store.find("users"):
        with store.begin() as t:
            for u, role, pid, sid in USERS:
                t.insert("users", u, {"username": u, "role": role, "patient_id": pid, "staff_id": sid,
                                      "pw": _hash(PASSWORD, os.urandom(8))}, uniq=u)

    @app.post("/v1/auth/login")
    def login(b: Login):
        u = store.get("users", b.username)
        good = False
        if u:
            salt = bytes.fromhex(u["pw"].split(":")[0])
            good = _hash(b.password, salt) == u["pw"]
        if not good:
            telemetry.counter("sh.auth.failures", reason="bad_credentials", service="identity")
            store.audit(b.username[:20], "unknown", "login.failed", "/v1/auth/login", "")
            raise AppError("AUTH_INVALID", "invalid credentials")
        store.audit(u["username"], u["role"], "login.ok", "/v1/auth/login", "sign-in")
        return {"access_token": create_token(u["username"], u["role"], u["patient_id"], u["staff_id"]),
                "token_type": "bearer", "expires_in": 900, "role": u["role"]}

    @app.get("/v1/auth/me")
    def me(p: Principal = Depends(require_role())):
        return {"sub": p.sub, "role": p.role, "patient_id": p.patient_id, "staff_id": p.staff_id}

    @app.get("/v1/roles")
    def roles(p: Principal = Depends(require_role())):
        return ROLES

    @app.get("/v1/audit")
    def audit(p: Principal = Depends(require_role("administrator"))):
        return store.audit_rows()[-200:]

    return svc.register()
