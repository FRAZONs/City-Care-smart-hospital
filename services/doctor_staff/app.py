from fastapi import Depends, Query
from pydantic import BaseModel, Field
from common.auth import Principal, require_role
from common.errors import AppError
from common.service import Service
from data.seed import DOCTORS
import datetime

ANY = require_role("patient", "receptionist", "doctor", "nurse", "lab_technician", "pharmacist", "billing_officer", "administrator")


class DoctorIn(BaseModel):
    id: str; name: str; department: str


def create_app():
    svc = Service("doctor_staff"); app, store = svc.app, svc.store
    if not store.find("doctors"):
        with store.begin() as t:
            for d in DOCTORS:
                t.insert("doctors", d["id"], d)

    def ensure_slots(doctor_id: str, date: str):
        marker = f"{doctor_id}|{date}"
        try:
            with store.begin() as t:
                t.insert("daygen", marker, {"doctor_id": doctor_id, "date": date}, uniq=marker)
                day = datetime.date.fromisoformat(date)
                if day.weekday() < 6:  # Mon-Sat, 09:00-13:00 in 30-minute slots
                    for h in range(9, 13):
                        for m in (0, 30):
                            start = f"{date}T{h:02d}:{m:02d}"
                            t.insert("slots", f"{doctor_id}-{start}", {"doctor_id": doctor_id, "start": start, "status": "free"})
        except AppError:
            pass  # another request generated them first

    @app.get("/v1/doctors")
    def doctors(department: str | None = None, p: Principal = Depends(ANY)):
        return [d for d in store.find("doctors") if not department or d["department"] == department]

    @app.get("/v1/doctors/{did}")
    def doctor(did: str, p: Principal = Depends(ANY)):
        d = store.get("doctors", did)
        if not d:
            raise AppError("NOT_FOUND", "doctor not found")
        return d

    @app.post("/v1/doctors", status_code=201)
    def add_doctor(b: DoctorIn, p: Principal = Depends(require_role("administrator"))):
        store.insert("doctors", b.id, b.model_dump())
        return b

    @app.get("/v1/doctors/{did}/slots")
    def slots(did: str, date: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"), p: Principal = Depends(ANY)):
        if not store.get("doctors", did):
            raise AppError("NOT_FOUND", "doctor not found")
        ensure_slots(did, date)
        return [{"slot_id": s["id"], "doctor_id": did, "start": s["start"], "status": s["status"]}
                for s in store.find("slots", doctor_id=did) if s["start"].startswith(date)]

    @app.post("/v1/slots/{slot_id}/block")
    def block(slot_id: str, p: Principal = Depends(require_role("administrator"))):
        s = store.get("slots", slot_id)
        if not s:
            raise AppError("NOT_FOUND", "slot not found")
        store.update("slots", slot_id, {**s, "status": "blocked"})
        return {"slot_id": slot_id, "status": "blocked"}

    @app.post("/v1/slots/{slot_id}/unblock")
    def unblock(slot_id: str, p: Principal = Depends(require_role("administrator"))):
        s = store.get("slots", slot_id)
        if not s:
            raise AppError("NOT_FOUND", "slot not found")
        store.update("slots", slot_id, {**s, "status": "free"})
        return {"slot_id": slot_id, "status": "free"}

    for et in ("AppointmentBooked", "AppointmentRescheduled", "AppointmentCancelled"):
        @svc.consume(et)
        def load(t, env, _et=et):  # keeps a per-doctor workload counter (own data, derived from events)
            did = env["data"]["doctor_id"]
            cur = t.get("workload", did) or {"doctor_id": did, "booked": 0}
            cur["booked"] += {"AppointmentBooked": 1, "AppointmentCancelled": -1}.get(_et, 0)
            (t.update if t.get("workload", did) else (lambda c, i, d: t.insert(c, i, d)))("workload", did, cur)

    return svc.register()
