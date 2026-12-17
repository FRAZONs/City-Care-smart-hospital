import re
from fastapi import Depends, Request
from pydantic import BaseModel, Field
from common.auth import Principal, check_patient_scope, require_role
from common.errors import AppError
from common.logging import patient_ref
from common.service import Service
from common.store import new_id
from data.seed import PATIENTS


class PatientIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    dob: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    phone: str = Field(pattern=r"^\+?\d{7,15}$")
    consent: bool


class PatientUpdate(BaseModel):
    phone: str | None = Field(default=None, pattern=r"^\+?\d{7,15}$")
    address: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=100)


def _minimal(d): return {"id": d["id"], "name": d["name"]}


def create_app():
    svc = Service("patient"); app, store = svc.app, svc.store
    if not store.find("patients"):
        with store.begin() as t:
            for p in PATIENTS:
                t.insert("patients", p["id"], p, uniq=f"{p['name'].lower()}|{p['dob']}|{p['phone']}")

    @app.post("/v1/patients", status_code=201)
    def register(b: PatientIn, p: Principal = Depends(require_role("receptionist"))):
        if not b.consent:
            raise AppError("VALIDATION_ERROR", "consent is required", 422)
        pid = new_id("P")
        with store.begin() as t:  # duplicate check = unique key, race-free
            row = t.insert("patients", pid, b.model_dump(), uniq=f"{b.name.lower()}|{b.dob}|{b.phone}")
            t.audit(p.sub, p.role, "patient.create", f"patient/{patient_ref(pid)}", "registration")
            t.emit("PatientRegistered", {"patient_id": pid}, pid)
        return {"id": pid}

    @app.get("/v1/patients/{pid}")
    def read(pid: str, request: Request, p: Principal = Depends(require_role(
            "patient", "receptionist", "doctor", "nurse", "lab_technician", "pharmacist", "billing_officer", "administrator"))):
        check_patient_scope(request, p, pid)
        d = store.get("patients", pid)
        if not d:
            raise AppError("NOT_FOUND", "patient not found")
        store.audit(p.sub, p.role, "patient.read", f"patient/{patient_ref(pid)}", "care")
        return _minimal(d) if p.role in ("lab_technician", "pharmacist", "billing_officer") else d

    @app.put("/v1/patients/{pid}")
    def update(pid: str, b: PatientUpdate, request: Request, p: Principal = Depends(require_role("patient", "receptionist"))):
        check_patient_scope(request, p, pid)
        d = store.get("patients", pid)
        if not d:
            raise AppError("NOT_FOUND", "patient not found")
        with store.begin() as t:
            t.update("patients", pid, {**d, **b.model_dump(exclude_none=True)})
            t.audit(p.sub, p.role, "patient.update", f"patient/{patient_ref(pid)}", "contact update")
        return {"id": pid, "updated": True}

    @app.get("/v1/patients")
    def search(query: str = "", p: Principal = Depends(require_role("receptionist", "doctor", "nurse"))):
        q = query.lower()
        return [_minimal(d) for d in store.find("patients") if q in d["name"].lower()][:50]

    @app.get("/v1/patients/{pid}/contact")
    def contact(pid: str, request: Request, p: Principal = Depends(require_role("patient", "receptionist"))):
        check_patient_scope(request, p, pid)
        d = store.get("patients", pid)
        if not d:
            raise AppError("NOT_FOUND", "patient not found")
        return {"patient_id": pid, "phone_masked": "*" * (len(d["phone"]) - 3) + d["phone"][-3:], "channel": "sms"}

    return svc.register()
