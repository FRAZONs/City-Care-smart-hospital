"""OPD queue service: reception issues a token at check-in, the doctor calls the next patient, nurses and the lobby board read it."""
import datetime
from fastapi import Depends
from pydantic import BaseModel, Field
from common import telemetry
from common.auth import Principal, require_role
from common.errors import AppError
from common.logging import patient_ref
from common.service import Service
from common.store import new_id, now

ISSUE = require_role("receptionist", "administrator")
CALL = require_role("doctor", "receptionist", "administrator")
READ = require_role("receptionist", "doctor", "nurse", "administrator")


class TokenIn(BaseModel):
    patient_id: str = Field(min_length=3, max_length=40)
    doctor_id: str = Field(min_length=2, max_length=40)
    appointment_id: str | None = Field(default=None, max_length=40)


def create_app():
    svc = Service("queue"); app, store = svc.app, svc.store

    def active(doctor_id=None):
        rows = [t for t in store.find("tokens") if t["status"] in ("waiting", "called")]
        if doctor_id:
            rows = [t for t in rows if t["doctor_id"] == doctor_id]
        telemetry.gauge("sh.queue.waiting", sum(t["status"] == "waiting" for t in rows))
        return sorted(rows, key=lambda t: (t["status"] != "called", t["number"]))

    @app.post("/v1/tokens", status_code=201)
    def issue(b: TokenIn, p: Principal = Depends(ISSUE)):
        today = datetime.date.today().isoformat()
        with store.begin() as t:
            if b.appointment_id:
                for x in t.find("tokens"):
                    if x.get("appointment_id") == b.appointment_id:
                        return x  # idempotent: one token per appointment
            n = 1 + sum(1 for x in t.find("tokens") if x["doctor_id"] == b.doctor_id and x["day"] == today)
            tid = new_id("TOK")
            doc = {"id": tid, "number": n, "day": today, "patient_id": b.patient_id, "doctor_id": b.doctor_id,
                   "appointment_id": b.appointment_id, "status": "waiting", "issued_at": now(), "called_at": None}
            t.insert("tokens", tid, doc)
            t.audit(p.sub, p.role, "token.issue", f"token/{tid}/{patient_ref(b.patient_id)}", "queue")
        telemetry.counter("sh.queue.tokens_issued")
        return doc

    @app.get("/v1/queue")
    def queue(doctor_id: str | None = None, p: Principal = Depends(READ)):
        if p.role == "doctor":
            doctor_id = p.staff_id  # a doctor only ever sees their own queue
        return active(doctor_id)

    @app.get("/v1/board")
    def board(p: Principal = Depends(require_role("receptionist", "doctor", "nurse", "administrator", "patient"))):
        rows = active(); out = {}
        for t in rows:
            d = out.setdefault(t["doctor_id"], {"now_serving": None, "waiting": 0})
            if t["status"] == "called": d["now_serving"] = t["number"]
            else: d["waiting"] += 1
        return out

    @app.get("/v1/my")
    def mine(p: Principal = Depends(require_role("patient"))):
        rows = active(); res = []
        for t in rows:
            if t["patient_id"] == p.patient_id:
                ahead = sum(1 for x in rows if x["doctor_id"] == t["doctor_id"] and x["status"] == "waiting" and x["number"] < t["number"])
                res.append({**t, "ahead": ahead})
        return res

    def move(tid, status, p, who):
        t0 = store.get("tokens", tid)
        if not t0:
            raise AppError("NOT_FOUND", "token not found")
        if p.role == "doctor" and t0["doctor_id"] != p.staff_id:
            raise AppError("AUTH_FORBIDDEN", "access denied", 403)
        ok = {"called": ("waiting",), "done": ("called", "waiting"), "skipped": ("waiting", "called")}[status]
        if t0["status"] not in ok:
            raise AppError("DB_CONFLICT", f"token is {t0['status']}", 409)
        doc = {**t0, "status": status, **({"called_at": now()} if status == "called" else {})}
        with store.begin() as t:
            t.update("tokens", tid, doc); t.audit(p.sub, p.role, f"token.{status}", f"token/{tid}", "queue")
        telemetry.counter("sh.queue.moves", to=status)
        return doc

    @app.post("/v1/tokens/{tid}/call")
    def call(tid: str, p: Principal = Depends(CALL)):
        return move(tid, "called", p, "call")

    @app.post("/v1/tokens/{tid}/complete")
    def complete(tid: str, p: Principal = Depends(require_role("doctor", "administrator"))):
        return move(tid, "done", p, "done")

    @app.post("/v1/tokens/{tid}/skip")
    def skip(tid: str, p: Principal = Depends(CALL)):
        return move(tid, "skipped", p, "skip")

    return svc.register()
