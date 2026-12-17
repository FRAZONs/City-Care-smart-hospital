import datetime
from typing import Literal
from fastapi import Depends, Query, Request
from pydantic import BaseModel, Field
from common import telemetry
from common.auth import Principal, check_patient_scope, require_role, token_of
from common.client import call, ok
from common.errors import AppError
from common.logging import patient_ref
from common.service import Service
from common.store import new_id, now

SLOT = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
READERS = ("patient", "receptionist", "doctor", "nurse", "billing_officer", "administrator")


class BookIn(BaseModel):
    patient_id: str
    doctor_id: str
    slot: str = SLOT
    channel: Literal["agent", "portal", "reception"] = "portal"
    walk_in: bool = False


class ChangeIn(BaseModel):
    action: Literal["cancel", "reschedule"]
    slot: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")


class WaitIn(BaseModel):
    patient_id: str
    doctor_id: str
    slot: str = SLOT


def create_app():
    svc = Service("appointment"); app, store = svc.app, svc.store

    def event_data(a):
        return {"appointment_id": a["id"], "patient_id": a["patient_id"], "doctor_id": a["doctor_id"], "slot": a["slot"],
                "department": a.get("department")}

    def free_slot_check(request, doctor_id, slot):
        r = ok(call("doctor_staff", "GET", f"/v1/doctors/{doctor_id}/slots?date={slot[:10]}", token=token_of(request)))
        if not any(s["start"] == slot and s["status"] == "free" for s in r):
            raise AppError("DB_CONFLICT", "slot not available", 409)

    @app.get("/v1/slots/search")
    def search(request: Request, department: str, date: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
               p: Principal = Depends(require_role("patient", "receptionist", "nurse", "doctor"))):
        docs = ok(call("doctor_staff", "GET", f"/v1/doctors?department={department}", token=token_of(request)))
        out = []
        for d in docs:
            taken = {a["slot"] for a in store.find("appointments", doctor_id=d["id"], status="booked")}
            for s in ok(call("doctor_staff", "GET", f"/v1/doctors/{d['id']}/slots?date={date}", token=token_of(request))):
                if s["status"] == "free" and s["start"] not in taken:
                    out.append({"doctor_id": d["id"], "doctor": d["name"], "department": department, "slot": s["start"]})
        return out

    @app.post("/v1/appointments", status_code=201)
    def book(b: BookIn, request: Request, p: Principal = Depends(require_role("patient", "receptionist"))):
        check_patient_scope(request, p, b.patient_id)
        doc = ok(call("doctor_staff", "GET", f"/v1/doctors/{b.doctor_id}", token=token_of(request)))
        if not b.walk_in:
            free_slot_check(request, b.doctor_id, b.slot)
        aid = new_id("A")
        with store.begin() as t:  # unique (doctor, slot) -> concurrent double booking gets 409
            a = t.insert("appointments", aid, {"patient_id": b.patient_id, "doctor_id": b.doctor_id, "slot": b.slot,
                                               "department": doc["department"], "status": "booked", "channel": b.channel,
                                               "walk_in": b.walk_in, "created": now()},
                         uniq=None if b.walk_in else f"{b.doctor_id}|{b.slot}")
            t.audit(p.sub, p.role, "appointment.create", f"appointment/{aid}", "booking")
            t.emit("AppointmentBooked", event_data(a), b.patient_id)
        telemetry.counter("sh.appointments.booked", channel=b.channel, department=doc["department"])
        return a

    @app.get("/v1/appointments/{aid}")
    def read(aid: str, request: Request, p: Principal = Depends(require_role(*READERS))):
        a = store.get("appointments", aid)
        if not a:
            raise AppError("NOT_FOUND", "appointment not found")
        check_patient_scope(request, p, a["patient_id"])
        return a

    @app.get("/v1/appointments")
    def list_(request: Request, patient_id: str | None = None, p: Principal = Depends(require_role(*READERS))):
        if p.role == "patient":
            patient_id = p.patient_id
        return [a for a in store.find("appointments") if not patient_id or a["patient_id"] == patient_id]

    @app.put("/v1/appointments/{aid}")
    def change(aid: str, b: ChangeIn, request: Request, p: Principal = Depends(require_role("patient", "receptionist"))):
        a = store.get("appointments", aid)
        if not a:
            raise AppError("NOT_FOUND", "appointment not found")
        check_patient_scope(request, p, a["patient_id"])
        if a["status"] != "booked":
            raise AppError("VALIDATION_ERROR", "appointment is not active", 409)
        if b.action == "cancel":
            offer = next((w for w in store.find("waitlist", doctor_id=a["doctor_id"], slot=a["slot"], status="waiting")), None)
            with store.begin() as t:
                a2 = t.update("appointments", aid, {**a, "status": "cancelled"}, uniq=None)  # releases the slot
                if offer:
                    t.update("waitlist", offer["id"], {**offer, "status": "offered"})
                t.audit(p.sub, p.role, "appointment.cancel", f"appointment/{aid}", "cancel")
                t.emit("AppointmentCancelled", {**event_data(a2), "offered_to": offer["patient_id"] if offer else None}, a["patient_id"])
            return a2
        if not b.slot:
            raise AppError("VALIDATION_ERROR", "slot is required to reschedule", 422)
        free_slot_check(request, a["doctor_id"], b.slot)
        with store.begin() as t:
            a2 = t.update("appointments", aid, {**a, "slot": b.slot}, uniq=f"{a['doctor_id']}|{b.slot}")
            t.audit(p.sub, p.role, "appointment.reschedule", f"appointment/{aid}", "reschedule")
            t.emit("AppointmentRescheduled", event_data(a2), a["patient_id"])
        return a2

    @app.post("/v1/appointments/{aid}/checkin")
    def checkin(aid: str, p: Principal = Depends(require_role("receptionist"))):
        a = store.get("appointments", aid)
        if not a:
            raise AppError("NOT_FOUND", "appointment not found")
        if a["status"] != "booked":
            raise AppError("VALIDATION_ERROR", "appointment is not active", 409)
        with store.begin() as t:
            a2 = t.update("appointments", aid, {**a, "status": "checked_in", "checked_in_at": now()})
            t.emit("PatientCheckedIn", {"appointment_id": aid, "patient_id": a["patient_id"], "doctor_id": a["doctor_id"],
                                        "time": a2["checked_in_at"]}, a["patient_id"])
        return a2

    @app.post("/v1/appointments/{aid}/noshow")
    def noshow(aid: str, p: Principal = Depends(require_role("receptionist"))):
        a = store.get("appointments", aid)
        if not a or a["status"] != "booked":
            raise AppError("NOT_FOUND", "no active appointment")
        store.update("appointments", aid, {**a, "status": "no_show"}, uniq=None)
        telemetry.counter("sh.appointments.noshow", department=a["department"])
        return {"id": aid, "status": "no_show"}

    @app.post("/v1/waitlist", status_code=201)
    def wait(b: WaitIn, request: Request, p: Principal = Depends(require_role("patient", "receptionist"))):
        check_patient_scope(request, p, b.patient_id)
        return store.insert("waitlist", new_id("W"), {**b.model_dump(), "status": "waiting"})

    @app.get("/v1/stats")
    def stats(p: Principal = Depends(require_role("administrator"))):
        allp = store.find("appointments")
        by = {}
        for a in allp:
            by[a["status"]] = by.get(a["status"], 0) + 1
        done = by.get("no_show", 0) + by.get("checked_in", 0)
        return {"by_status": by, "total": len(allp), "noshow_rate": round(by.get("no_show", 0) / done, 3) if done else 0.0}

    return svc.register()
