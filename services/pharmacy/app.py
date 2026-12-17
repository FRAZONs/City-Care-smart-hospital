from fastapi import Depends
from pydantic import BaseModel
from common import telemetry
from common.auth import Principal, require_role
from common.errors import AppError
from common.logging import patient_ref
from common.service import Service
from common.store import now
from data.seed import DRUGS


class VerifyIn(BaseModel):
    prescription_id: str
    decision: str  # approve | override
    reason: str | None = None


class DispenseIn(BaseModel):
    prescription_id: str


def create_app():
    svc = Service("pharmacy"); app, store = svc.app, svc.store
    if not store.find("drugs"):
        with store.begin() as t:
            for id_, name, cat, stock, reorder, price in DRUGS:
                t.insert("drugs", id_, {"name": name, "category": cat, "stock": stock, "reorder_level": reorder, "unit_price": price})

    @svc.consume("PrescriptionIssued")
    def queue(t, env):
        d = env["data"]
        t.insert("queue", d["prescription_id"], {"patient_id": d.get("patient_id"), "doctor_id": d.get("doctor_id"), "items": d["items"], "status": "pending"})

    @app.get("/v1/pharmacy/queue")
    def get_queue(p: Principal = Depends(require_role("pharmacist", "doctor", "nurse"))):
        return [q for q in store.find("queue") if q["status"] in ("pending", "verified")]

    @app.get("/v1/pharmacy/prescriptions/{rid}")
    def get_rx(rid: str, p: Principal = Depends(require_role("pharmacist", "doctor"))):
        q = store.get("queue", rid)
        if not q:
            raise AppError("NOT_FOUND", "prescription not in queue")
        store.audit(p.sub, p.role, "prescription.read", f"prescription/{rid}/{patient_ref(q['patient_id'])}", "verification")
        return q

    @app.get("/v1/stock")
    def stock(drug_id: str | None = None, p: Principal = Depends(require_role("pharmacist", "administrator", "doctor"))):
        return [{"drug_id": d["id"], **{k: d[k] for k in ("name", "category", "stock", "reorder_level", "unit_price")}}
                for d in store.find("drugs") if not drug_id or d["id"] == drug_id]

    @app.post("/v1/pharmacy/verify")
    def verify(b: VerifyIn, p: Principal = Depends(require_role("pharmacist"))):
        q = store.get("queue", b.prescription_id)
        if not q:
            raise AppError("NOT_FOUND", "prescription not in queue")
        if b.decision not in ("approve", "override"):
            raise AppError("VALIDATION_ERROR", "decision must be approve or override", 422)
        if b.decision == "override" and not (b.reason and b.reason.strip()):
            raise AppError("VALIDATION_ERROR", "an override needs a reason", 422)
        with store.begin() as t:
            t.update("queue", b.prescription_id, {**q, "status": "verified", "decision": b.decision, "reason": b.reason, "verified_by": p.sub})
            t.audit(p.sub, p.role, f"pharmacy.{b.decision}", f"prescription/{b.prescription_id}", b.reason or "verified")
        telemetry.counter("sh.agent.approvals", agent="pharmacy_safety", outcome="approved" if b.decision == "approve" else "rejected")
        return {"prescription_id": b.prescription_id, "status": "verified"}

    @app.post("/v1/dispense")
    def dispense(b: DispenseIn, p: Principal = Depends(require_role("pharmacist"))):
        q = store.get("queue", b.prescription_id)
        if not q:
            raise AppError("NOT_FOUND", "prescription not in queue")
        if q["status"] != "verified":
            raise AppError("VALIDATION_ERROR", "prescription must be verified first", 409)
        out, low = [], []
        with store.begin() as t:
            for it in q["items"]:
                d = t.get("drugs", it["drug_id"])
                if not d or d["stock"] < it["qty"]:
                    raise AppError("DB_CONFLICT", f"insufficient stock for {it['drug_id']}", 409)
                d["stock"] -= it["qty"]; t.update("drugs", d["id"], d)
                out.append({"drug_id": d["id"], "qty": it["qty"], "unit_price": d["unit_price"]})
                if d["stock"] <= d["reorder_level"]:
                    low.append(d)
            t.update("queue", b.prescription_id, {**q, "status": "dispensed", "dispensed_at": now()})
            t.audit(p.sub, p.role, "pharmacy.dispense", f"prescription/{b.prescription_id}/{patient_ref(q['patient_id'])}", "dispense")
            t.emit("MedicationDispensed", {"prescription_id": b.prescription_id, "items": out, "patient_id": q["patient_id"]}, q["patient_id"])
            for d in low:
                t.emit("StockBelowReorderLevel", {"drug_id": d["id"], "level": d["stock"]})
        for d in low:
            telemetry.counter("sh.pharmacy.stock_low", category=d["category"])
        return {"prescription_id": b.prescription_id, "status": "dispensed"}

    return svc.register()
