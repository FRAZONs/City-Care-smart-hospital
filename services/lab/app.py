from fastapi import Depends, Request
from pydantic import BaseModel, Field
from common import telemetry
from common.auth import Principal, check_patient_scope, require_role
from common.errors import AppError
from common.logging import patient_ref
from common.service import Service
from common.store import new_id, now
from data.seed import LAB_RANGES
import datetime

SLO_ACK_SECONDS = 60


class Result(BaseModel):
    test: str
    value: float


class ResultsIn(BaseModel):
    results: list[Result] = Field(min_length=1)


def analyze(test: str, value: float) -> dict:
    lo, hi, clo, chi, unit = LAB_RANGES[test]
    flag = "critical" if (value < clo or value > chi) else "low" if value < lo else "high" if value > hi else "normal"
    return {"test": test, "value": value, "unit": unit, "range": [lo, hi], "flag": flag}


def create_app():
    svc = Service("lab"); app, store = svc.app, svc.store

    @svc.consume("LabOrdered")
    def ordered(t, env):
        d = env["data"]
        t.insert("orders", d["order_id"], {"patient_id": d.get("patient_id"), "doctor_id": d.get("doctor_id"), "tests": d["tests"],
                                            "status": "ordered", "ordered_at": env["occurred_at"], "released": False})

    def order(oid):
        o = store.get("orders", oid)
        if not o:
            raise AppError("NOT_FOUND", "order not found")
        return o

    @app.get("/v1/lab/reference-ranges/{test}")
    def ranges(test: str, p: Principal = Depends(require_role("lab_technician", "doctor", "nurse"))):
        if test not in LAB_RANGES:
            raise AppError("NOT_FOUND", "unknown test")
        lo, hi, clo, chi, unit = LAB_RANGES[test]
        return {"test": test, "low": lo, "high": hi, "critical_low": clo, "critical_high": chi, "unit": unit}

    @app.get("/v1/lab/orders")
    def orders(request: Request, patient_id: str | None = None, status: str | None = None,
               p: Principal = Depends(require_role("patient", "doctor", "nurse", "lab_technician"))):
        rows = store.find("orders")
        if p.role == "patient":
            rows = [o for o in rows if o["patient_id"] == p.patient_id and o["released"]]
        if patient_id:
            rows = [o for o in rows if o["patient_id"] == patient_id]
        if status:
            rows = [o for o in rows if o["status"] == status]
        return rows

    @app.get("/v1/lab/orders/{oid}")
    def get(oid: str, request: Request, p: Principal = Depends(require_role("patient", "doctor", "nurse", "lab_technician"))):
        o = order(oid)
        check_patient_scope(request, p, o["patient_id"])
        if p.role == "patient" and not o["released"]:
            raise AppError("AUTH_FORBIDDEN", "result not released", 403)
        store.audit(p.sub, p.role, "lab.read", f"order/{oid}/{patient_ref(o['patient_id'])}", "care")
        return o

    @app.post("/v1/lab/orders/{oid}/results")
    def enter(oid: str, b: ResultsIn, p: Principal = Depends(require_role("lab_technician"))):
        o = order(oid)
        if o["status"] != "ordered":
            raise AppError("VALIDATION_ERROR", "results already entered", 409)
        unknown = [r.test for r in b.results if r.test not in LAB_RANGES]
        if unknown:
            raise AppError("VALIDATION_ERROR", f"unknown tests: {unknown}", 422)
        res = [analyze(r.test, r.value) for r in b.results]
        crit = [r for r in res if r["flag"] == "critical"]
        o.update(status="resulted", results=res, resulted_at=now(), critical_status="pending" if crit else None)
        with store.begin() as t:
            t.update("orders", oid, o)
            t.audit(p.sub, p.role, "lab.write", f"order/{oid}/{patient_ref(o['patient_id'])}", "result entry")
            t.emit("LabResultReady", {"order_id": oid, "result_ref": f"lab/{oid}", "abnormal": any(r["flag"] != "normal" for r in res),
                                      "tests": o["tests"], "patient_id": o["patient_id"], "doctor_id": o["doctor_id"]}, o["patient_id"])
            for r in crit:
                t.emit("CriticalLabValueDetected", {"order_id": oid, "test": r["test"], "value": r["value"],
                                                    "patient_id": o["patient_id"], "doctor_id": o["doctor_id"]}, o["patient_id"])
        ms = (datetime.datetime.fromisoformat(o["resulted_at"]) - datetime.datetime.fromisoformat(o["ordered_at"])).total_seconds() * 1000
        telemetry.histogram("sh.lab.turnaround_ms", ms, test_group=o["tests"][0])
        return o

    @app.post("/v1/lab/orders/{oid}/ack")
    def ack(oid: str, p: Principal = Depends(require_role("doctor"))):
        """Doctor acknowledges a critical value; within the SLO -> acknowledged, otherwise late."""
        o = order(oid)
        if o.get("critical_status") != "pending":
            raise AppError("VALIDATION_ERROR", "no pending critical alert", 409)
        age = (datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(o["resulted_at"])).total_seconds()
        status = "acknowledged" if age <= SLO_ACK_SECONDS else "late"
        o["critical_status"] = status
        with store.begin() as t:
            t.update("orders", oid, o); t.audit(p.sub, p.role, "lab.critical_ack", f"order/{oid}", status)
        telemetry.counter("sh.lab.critical_alerts", status=status)
        return {"order_id": oid, "critical_status": status, "seconds": round(age, 1)}

    @app.get("/v1/lab/critical")
    def critical(p: Principal = Depends(require_role("doctor", "lab_technician", "administrator"))):
        return [o for o in store.find("orders") if o.get("critical_status") == "pending"]

    @app.post("/v1/lab/orders/{oid}/release")
    def release(oid: str, p: Principal = Depends(require_role("doctor"))):
        o = order(oid)
        if o["status"] != "resulted":
            raise AppError("VALIDATION_ERROR", "no results to release", 409)
        o["released"] = True
        with store.begin() as t:
            t.update("orders", oid, o); t.audit(p.sub, p.role, "lab.release", f"order/{oid}", "patient release")
        return {"order_id": oid, "released": True}

    return svc.register()
