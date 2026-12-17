import datetime
from fastapi import Depends, Request
from pydantic import BaseModel, Field
from common import telemetry
from common.auth import Principal, check_patient_scope, require_role
from common.errors import AppError
from common.logging import patient_ref
from common.service import Service
from common.store import new_id, now

CLIN = ("doctor", "nurse")


class EncounterIn(BaseModel):
    patient_id: str
    doctor_id: str | None = None


class NotesIn(BaseModel):
    complaints: str | None = Field(default=None, max_length=2000)
    diagnosis: str | None = Field(default=None, max_length=2000)
    plan: str | None = Field(default=None, max_length=2000)


class VitalsIn(BaseModel):
    pulse: int = Field(ge=20, le=250)
    systolic: int = Field(ge=50, le=260)
    diastolic: int = Field(ge=30, le=160)
    temp_c: float = Field(ge=30, le=45)
    spo2: int = Field(ge=50, le=100)


class OrderIn(BaseModel):
    tests: list[str] = Field(min_length=1, max_length=10)


class Item(BaseModel):
    drug_id: str
    dose_mg: int = Field(gt=0, le=5000)
    qty: int = Field(gt=0, le=200)


class RxIn(BaseModel):
    encounter_id: str
    items: list[Item] = Field(min_length=1, max_length=10)


class AllergyIn(BaseModel):
    substance: str = Field(min_length=2, max_length=50)


class SummaryIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    sources: list[str] = []


def create_app():
    svc = Service("emr"); app, store = svc.app, svc.store

    def enc(eid):
        e = store.get("encounters", eid)
        if not e:
            raise AppError("NOT_FOUND", "encounter not found")
        return e

    def audited(t, p, action, e, purpose):
        t.audit(p.sub, p.role, action, f"encounter/{e['id']}/{patient_ref(e['patient_id'])}", purpose)

    # ---------- consumers ----------
    @svc.consume("PatientCheckedIn")
    def open_encounter(t, env):
        d = env["data"]
        t.insert("encounters", new_id("E"), {"patient_id": d["patient_id"], "doctor_id": d.get("doctor_id"), "appointment_id": d["appointment_id"],
                                              "status": "open", "checked_in_at": d["time"], "notes": {}, "history": [], "vitals": [], "orders": [], "prescriptions": []},
                 uniq=f"appt:{d['appointment_id']}")

    @svc.consume("PatientRegistered")
    def chart(t, env):
        t.insert("charts", env["data"]["patient_id"], {"patient_id": env["data"]["patient_id"], "allergies": []})

    @svc.consume("LabResultReady")
    def lab_ready(t, env):
        d = env["data"]
        t.insert("results", d["order_id"], {"order_id": d["order_id"], "result_ref": d["result_ref"], "abnormal": d["abnormal"]})

    @svc.consume("MedicationDispensed")
    def dispensed(t, env):
        rx = t.get("prescriptions", env["data"]["prescription_id"])
        if rx:
            t.update("prescriptions", rx["id"], {**rx, "status": "dispensed"})

    for et in ("PatientAdmitted", "PatientDischarged"):
        @svc.consume(et)
        def adm(t, env, _et=et):
            d = env["data"]
            t.insert("admissions_log", new_id("L"), {"event": _et, "admission_id": d["admission_id"], "at": env["occurred_at"]})

    # ---------- API ----------
    @app.post("/v1/encounters", status_code=201)
    def create(b: EncounterIn, p: Principal = Depends(require_role("doctor"))):
        eid = new_id("E")
        with store.begin() as t:
            e = t.insert("encounters", eid, {"patient_id": b.patient_id, "doctor_id": b.doctor_id or p.staff_id, "status": "open",
                                             "checked_in_at": None, "notes": {}, "history": [], "vitals": [], "orders": [], "prescriptions": []})
            audited(t, p, "encounter.create", e, "care")
        return e

    @app.get("/v1/encounters")
    def by_patient(patient_id: str, p: Principal = Depends(require_role(*CLIN))):
        rows = store.find("encounters", patient_id=patient_id)
        store.audit(p.sub, p.role, "encounter.list", f"patient/{patient_ref(patient_id)}", "care")
        return rows

    @app.get("/v1/encounters/{eid}")
    def read(eid: str, request: Request, p: Principal = Depends(require_role("patient", "doctor", "nurse"))):
        e = enc(eid)
        check_patient_scope(request, p, e["patient_id"])
        store.audit(p.sub, p.role, "encounter.read", f"encounter/{eid}/{patient_ref(e['patient_id'])}", "care")
        if p.role == "patient":  # summary only, and only once the doctor approved it
            s = e.get("summary") if (e.get("summary") or {}).get("status") == "approved" else None
            return {"id": eid, "summary": s}
        return e

    @app.put("/v1/encounters/{eid}")
    def notes(eid: str, b: NotesIn, p: Principal = Depends(require_role("doctor"))):
        e = enc(eid)
        first = not e["notes"]
        new = b.model_dump(exclude_none=True)
        with store.begin() as t:
            if e["notes"]:  # amendments keep history
                e["history"].append({"at": now(), "by": p.sub, "previous": e["notes"]})
            e["notes"] = {**e["notes"], **new, "author": p.sub, "at": now()}
            t.update("encounters", eid, e)
            audited(t, p, "encounter.write", e, "consultation")
        if first and e.get("checked_in_at"):
            wait = (datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(e["checked_in_at"])).total_seconds() * 1000
            telemetry.histogram("sh.opd.wait_ms", max(wait, 0), department="general")
        return e

    @app.post("/v1/encounters/{eid}/vitals")
    def vitals(eid: str, b: VitalsIn, p: Principal = Depends(require_role("nurse", "doctor"))):
        e = enc(eid)
        e["vitals"].append({**b.model_dump(), "at": now(), "by": p.sub})
        with store.begin() as t:
            t.update("encounters", eid, e); audited(t, p, "vitals.write", e, "care")
        return e

    @app.post("/v1/encounters/{eid}/orders", status_code=201)
    def order(eid: str, b: OrderIn, p: Principal = Depends(require_role("doctor"))):
        e = enc(eid)
        oid = new_id("LO")
        e["orders"].append({"order_id": oid, "tests": b.tests, "at": now()})
        with store.begin() as t:
            t.update("encounters", eid, e)
            audited(t, p, "order.lab", e, "order")
            t.emit("LabOrdered", {"order_id": oid, "tests": b.tests, "patient_id": e["patient_id"], "doctor_id": e["doctor_id"], "encounter_id": eid}, e["patient_id"])
        return {"order_id": oid}

    @app.get("/v1/encounters/{eid}/orders")
    def orders(eid: str, p: Principal = Depends(require_role(*CLIN))):
        e = enc(eid)
        res = {r["order_id"]: r for r in store.find("results")}
        return [{**o, "result": res.get(o["order_id"])} for o in e["orders"]]

    @app.post("/v1/prescriptions", status_code=201)
    def prescribe(b: RxIn, p: Principal = Depends(require_role("doctor"))):
        e = enc(b.encounter_id)
        rid = new_id("RX")
        items = [i.model_dump() for i in b.items]
        with store.begin() as t:
            t.insert("prescriptions", rid, {"encounter_id": e["id"], "patient_id": e["patient_id"], "doctor_id": e["doctor_id"], "items": items, "status": "issued"})
            e["prescriptions"].append(rid); t.update("encounters", e["id"], e)
            audited(t, p, "prescription.write", e, "prescribe")
            t.emit("PrescriptionIssued", {"prescription_id": rid, "items": items, "patient_id": e["patient_id"], "doctor_id": e["doctor_id"]}, e["patient_id"])
        telemetry.counter("sh.prescriptions.issued")
        return {"prescription_id": rid}

    @app.get("/v1/prescriptions/{rid}")
    def rx(rid: str, p: Principal = Depends(require_role("doctor", "pharmacist", "nurse"))):
        r = store.get("prescriptions", rid)
        if not r:
            raise AppError("NOT_FOUND", "prescription not found")
        store.audit(p.sub, p.role, "prescription.read", f"prescription/{rid}", "care")
        return r

    @app.post("/v1/patients/{pid}/allergies", status_code=201)
    def add_allergy(pid: str, b: AllergyIn, p: Principal = Depends(require_role("doctor"))):
        c = store.get("charts", pid)
        with store.begin() as t:
            if c:
                c["allergies"].append(b.substance.lower()); t.update("charts", pid, c)
            else:
                t.insert("charts", pid, {"patient_id": pid, "allergies": [b.substance.lower()]})
            t.audit(p.sub, p.role, "allergy.write", f"patient/{patient_ref(pid)}", "care")
        return {"patient_id": pid}

    @app.get("/v1/patients/{pid}/allergies")
    def allergies(pid: str, p: Principal = Depends(require_role("doctor", "nurse", "pharmacist"))):
        c = store.get("charts", pid) or {"allergies": []}
        store.audit(p.sub, p.role, "allergy.read", f"patient/{patient_ref(pid)}", "safety check")
        return {"patient_id": pid, "allergies": c["allergies"]}

    @app.post("/v1/encounters/{eid}/summary")
    def save_draft(eid: str, b: SummaryIn, p: Principal = Depends(require_role("doctor"))):
        e = enc(eid)
        e["summary"] = {"text": b.text, "sources": b.sources, "status": "draft", "by": p.sub}
        with store.begin() as t:
            t.update("encounters", eid, e); audited(t, p, "summary.draft", e, "documentation")
        return {"id": eid, "status": "draft"}

    @app.post("/v1/encounters/{eid}/summary/approve")
    def approve(eid: str, b: SummaryIn | None = None, p: Principal = Depends(require_role("doctor"))):
        e = enc(eid)
        if not e.get("summary"):
            raise AppError("VALIDATION_ERROR", "no draft to approve", 409)
        if b:  # the doctor may have edited the draft before approving
            e["summary"]["text"] = b.text
        e["summary"]["status"] = "approved"
        with store.begin() as t:
            t.update("encounters", eid, e); audited(t, p, "summary.approve", e, "documentation")
        return {"id": eid, "status": "approved"}

    @app.post("/v1/encounters/{eid}/close")
    def close(eid: str, p: Principal = Depends(require_role("doctor"))):
        e = enc(eid)
        services = {"consultation": 1, "lab_tests": sum(len(o["tests"]) for o in e["orders"])}
        e["status"] = "closed"
        with store.begin() as t:
            t.update("encounters", eid, e); audited(t, p, "encounter.close", e, "care")
            t.emit("EncounterClosed", {"encounter_id": eid, "services": services, "patient_id": e["patient_id"]}, e["patient_id"])
        return e

    return svc.register()
