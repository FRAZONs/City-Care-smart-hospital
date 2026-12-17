import datetime
from fastapi import Depends
from pydantic import BaseModel, Field
from common import telemetry
from common.auth import Principal, require_role
from common.errors import AppError
from common.logging import patient_ref
from common.service import Service
from common.store import new_id, now
from data.seed import WARDS

W = require_role("nurse", "administrator")
R = require_role("nurse", "administrator", "receptionist", "doctor")


class AdmitIn(BaseModel):
    patient_id: str
    ward: str = "general"


class TransferIn(BaseModel):
    ward: str


class BedIn(BaseModel):
    status: str = Field(pattern="^(free|cleaning|maintenance)$")


def create_app():
    svc = Service("bed_ward"); app, store = svc.app, svc.store
    if not store.find("beds"):
        with store.begin() as t:
            for ward, n in WARDS.items():
                for i in range(1, n + 1):
                    t.insert("beds", f"B-{ward[0].upper()}{i}", {"ward": ward, "status": "free", "patient_id": None})

    def occupancy():
        beds = store.find("beds"); out = {}
        for w in WARDS:
            ws = [b for b in beds if b["ward"] == w]
            ratio = round(sum(b["status"] == "occupied" for b in ws) / len(ws), 3)
            out[w] = {"beds": len(ws), "occupied": sum(b["status"] == "occupied" for b in ws), "ratio": ratio}
            telemetry.gauge("sh.beds.occupancy_ratio", ratio, ward=w)
        return out

    def take_bed(t, ward, patient_id, adm_id, existing=None):
        for b in t.find("beds", ward=ward, status="free"):
            try:
                if existing:
                    t.update("admissions", adm_id, {**existing, "bed_id": b["id"], "ward": ward}, uniq=f"bed:{b['id']}")
                else:
                    t.insert("admissions", adm_id, {"patient_id": patient_id, "bed_id": b["id"], "ward": ward, "status": "admitted", "at": now()}, uniq=f"bed:{b['id']}")
                t.update("beds", b["id"], {**b, "status": "occupied", "patient_id": patient_id})
                return b
            except Exception:
                continue
        raise AppError("DB_CONFLICT", "no free bed in ward", 409)

    @app.post("/v1/admissions", status_code=201)
    def admit(b: AdmitIn, p: Principal = Depends(W)):
        if b.ward not in WARDS:
            raise AppError("VALIDATION_ERROR", "unknown ward", 422)
        aid = new_id("ADM")
        with store.begin() as t:  # one patient per bed: unique constraint on the active admission of a bed
            bed = take_bed(t, b.ward, b.patient_id, aid)
            t.audit(p.sub, p.role, "admission.create", f"admission/{aid}/{patient_ref(b.patient_id)}", "admission")
            t.emit("PatientAdmitted", {"admission_id": aid, "bed_id": bed["id"], "patient_id": b.patient_id}, b.patient_id)
        occupancy()
        return {"admission_id": aid, "bed_id": bed["id"], "ward": b.ward}

    def get_active(aid):
        a = store.get("admissions", aid)
        if not a or a["status"] != "admitted":
            raise AppError("NOT_FOUND", "no active admission")
        return a

    def free_bed(t, bed_id):
        bed = t.get("beds", bed_id); t.update("beds", bed_id, {**bed, "status": "cleaning", "patient_id": None})

    @app.post("/v1/admissions/{aid}/transfer")
    def transfer(aid: str, b: TransferIn, p: Principal = Depends(W)):
        a = get_active(aid)
        with store.begin() as t:
            old = a["bed_id"]
            nb = take_bed(t, b.ward, a["patient_id"], aid, existing=a)
            free_bed(t, old)
            t.audit(p.sub, p.role, "admission.transfer", f"admission/{aid}", "transfer")
        occupancy()
        return {"admission_id": aid, "bed_id": nb["id"]}

    def finish(aid, p, cancelled):
        a = get_active(aid)
        days = 0 if cancelled else max(1, (datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(a["at"])).days + 1)
        with store.begin() as t:
            t.update("admissions", aid, {**a, "status": "cancelled" if cancelled else "discharged", "ended_at": now()}, uniq=None)
            free_bed(t, a["bed_id"])
            t.audit(p.sub, p.role, "admission.cancel" if cancelled else "admission.discharge", f"admission/{aid}", "discharge")
            t.emit("PatientDischarged", {"admission_id": aid, "bed_id": a["bed_id"], "patient_id": a["patient_id"], "days": days, "cancelled": cancelled}, a["patient_id"])
        occupancy()
        return {"admission_id": aid, "status": "cancelled" if cancelled else "discharged", "days": days}

    @app.post("/v1/admissions/{aid}/discharge")
    def discharge(aid: str, p: Principal = Depends(W)):
        return finish(aid, p, False)

    @app.post("/v1/admissions/{aid}/cancel")
    def cancel(aid: str, p: Principal = Depends(W)):
        return finish(aid, p, True)

    @app.put("/v1/beds/{bid}")
    def bed(bid: str, b: BedIn, p: Principal = Depends(W)):
        cur = store.get("beds", bid)
        if not cur:
            raise AppError("NOT_FOUND", "bed not found")
        if cur["status"] == "occupied":
            raise AppError("DB_CONFLICT", "bed is occupied", 409)
        store.update("beds", bid, {**cur, "status": b.status})
        return {"id": bid, "status": b.status}

    @app.get("/v1/beds")
    def beds(p: Principal = Depends(R)):
        return store.find("beds")

    @app.get("/v1/occupancy")
    def occ(p: Principal = Depends(R)):
        return occupancy()

    return svc.register()
