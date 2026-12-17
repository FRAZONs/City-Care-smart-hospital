"""Internal service desk: doctors, nurses and reception raise requests to the laboratory, pharmacy, housekeeping or biomedical team;
the target team accepts and completes them. Routed by role, so every team only sees what is addressed to it."""
from fastapi import Depends
from pydantic import BaseModel, Field
from common import telemetry
from common.auth import Principal, require_role
from common.errors import AppError
from common.service import Service
from common.store import new_id, now

TEAM_ROLE = {"lab": "lab_technician", "pharmacy": "pharmacist", "housekeeping": "administrator", "biomedical": "administrator"}
CREATE = require_role("doctor", "nurse", "receptionist", "administrator")
ANY = require_role("doctor", "nurse", "receptionist", "administrator", "lab_technician", "pharmacist")


class RequestIn(BaseModel):
    to: str = Field(pattern=r"^(lab|pharmacy|housekeeping|biomedical)$")
    item: str = Field(min_length=3, max_length=120)
    urgency: str = Field(default="normal", pattern=r"^(normal|urgent)$")
    note: str = Field(default="", max_length=200)


def create_app():
    svc = Service("requests"); app, store = svc.app, svc.store

    @app.post("/v1/requests", status_code=201)
    def add(b: RequestIn, p: Principal = Depends(CREATE)):
        rid = new_id("REQ"); doc = {"id": rid, **b.model_dump(), "status": "open", "from_user": p.sub, "from_role": p.role, "created": now(), "handled_by": None}
        with store.begin() as t:
            t.insert("requests", rid, doc); t.audit(p.sub, p.role, "request.create", f"request/{rid}", "service desk")
        telemetry.counter("sh.requests.created", to=b.to, urgency=b.urgency)
        return doc

    @app.get("/v1/requests")
    def mine(p: Principal = Depends(ANY)):
        rows = store.find("requests")
        if p.role == "lab_technician": rows = [r for r in rows if r["to"] == "lab"]
        elif p.role == "pharmacist": rows = [r for r in rows if r["to"] == "pharmacy"]
        elif p.role != "administrator": rows = [r for r in rows if r["from_user"] == p.sub]
        return sorted(rows, key=lambda r: (r["status"] == "done", r["urgency"] != "urgent", r["created"]))

    def move(rid, status, p):
        r = store.get("requests", rid)
        if not r: raise AppError("NOT_FOUND", "request not found")
        if p.role != "administrator" and TEAM_ROLE[r["to"]] != p.role: raise AppError("AUTH_FORBIDDEN", "access denied", 403)
        if r["status"] == "done": raise AppError("DB_CONFLICT", "already completed", 409)
        doc = {**r, "status": status, "handled_by": p.sub}
        with store.begin() as t:
            t.update("requests", rid, doc); t.audit(p.sub, p.role, f"request.{status}", f"request/{rid}", "service desk")
        telemetry.counter("sh.requests.moves", to=status)
        return doc

    @app.post("/v1/requests/{rid}/accept")
    def accept(rid: str, p: Principal = Depends(require_role("lab_technician", "pharmacist", "administrator"))):
        return move(rid, "in_progress", p)

    @app.post("/v1/requests/{rid}/complete")
    def done(rid: str, p: Principal = Depends(require_role("lab_technician", "pharmacist", "administrator"))):
        return move(rid, "done", p)

    return svc.register()
