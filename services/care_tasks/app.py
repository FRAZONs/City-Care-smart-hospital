"""Care tasks and shift handover: doctors and nurses assign and tick off ward tasks, nurses leave a handover note per ward."""
from fastapi import Depends
from pydantic import BaseModel, Field
from common import telemetry
from common.auth import Principal, require_role
from common.errors import AppError
from common.logging import patient_ref
from common.service import Service
from common.store import new_id, now

CREATE = require_role("doctor", "nurse", "administrator")
READ = require_role("doctor", "nurse", "administrator")
WORK = require_role("nurse", "administrator")


class TaskIn(BaseModel):
    patient_id: str = Field(min_length=3, max_length=40)
    ward: str = Field(default="general", pattern=r"^(general|icu|maternity|pediatrics)$")
    title: str = Field(min_length=3, max_length=120)
    priority: str = Field(default="normal", pattern=r"^(low|normal|high|urgent)$")


class HandoverIn(BaseModel):
    ward: str = Field(pattern=r"^(general|icu|maternity|pediatrics)$")
    summary: str = Field(min_length=3, max_length=600)


def create_app():
    svc = Service("care_tasks"); app, store = svc.app, svc.store

    @app.post("/v1/tasks", status_code=201)
    def add(b: TaskIn, p: Principal = Depends(CREATE)):
        tid = new_id("TSK"); doc = {"id": tid, **b.model_dump(), "status": "open", "created_by": p.sub, "created_role": p.role, "created": now(), "done_at": None}
        with store.begin() as t:
            t.insert("tasks", tid, doc); t.audit(p.sub, p.role, "task.create", f"task/{tid}/{patient_ref(b.patient_id)}", "care")
        telemetry.counter("sh.care_tasks.created", priority=b.priority)
        return doc

    @app.get("/v1/tasks")
    def tasks(status: str | None = None, p: Principal = Depends(READ)):
        order = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
        rows = [t for t in store.find("tasks") if not status or t["status"] == status]
        return sorted(rows, key=lambda t: (t["status"] == "done", order[t["priority"]], t["created"]))

    def move(tid, status, p):
        t0 = store.get("tasks", tid)
        if not t0: raise AppError("NOT_FOUND", "task not found")
        if t0["status"] == "done": raise AppError("DB_CONFLICT", "task already done", 409)
        doc = {**t0, "status": status, "done_at": now() if status == "done" else None, "by": p.sub}
        with store.begin() as t:
            t.update("tasks", tid, doc); t.audit(p.sub, p.role, f"task.{status}", f"task/{tid}", "care")
        telemetry.counter("sh.care_tasks.moves", to=status)
        return doc

    @app.post("/v1/tasks/{tid}/start")
    def start(tid: str, p: Principal = Depends(WORK)):
        return move(tid, "in_progress", p)

    @app.post("/v1/tasks/{tid}/complete")
    def complete(tid: str, p: Principal = Depends(WORK)):
        return move(tid, "done", p)

    @app.post("/v1/handover", status_code=201)
    def handover(b: HandoverIn, p: Principal = Depends(WORK)):
        hid = new_id("HND"); doc = {"id": hid, **b.model_dump(), "by": p.sub, "at": now()}
        with store.begin() as t:
            t.insert("handovers", hid, doc); t.audit(p.sub, p.role, "handover.create", f"handover/{hid}", "care")
        return doc

    @app.get("/v1/handover")
    def handovers(p: Principal = Depends(READ)):
        return sorted(store.find("handovers"), key=lambda h: h["at"], reverse=True)[:20]

    return svc.register()
