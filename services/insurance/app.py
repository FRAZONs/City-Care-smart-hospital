"""Insurance service: policies and claim adjudication. Rule based: small claims within cover are approved automatically,
anything above remaining cover goes to a human reviewer. No policy means rejected."""
from fastapi import Depends
from pydantic import BaseModel, Field
from common import telemetry
from common.auth import Principal, require_role
from common.errors import AppError
from common.logging import patient_ref
from common.service import Service
from common.store import new_id, now

MANAGE = require_role("billing_officer", "administrator")
READ = require_role("billing_officer", "administrator", "patient", "receptionist")


class PolicyIn(BaseModel):
    patient_id: str = Field(min_length=3, max_length=40)
    insurer: str = Field(min_length=2, max_length=60, pattern=r"^[A-Za-z0-9 &.'-]+$")
    policy_no: str = Field(min_length=4, max_length=30, pattern=r"^[A-Za-z0-9-]+$")
    coverage_limit: float = Field(gt=0, le=10_000_000)
    copay_pct: float = Field(default=10, ge=0, le=100)


class ClaimIn(BaseModel):
    patient_id: str = Field(min_length=3, max_length=40)
    description: str = Field(min_length=3, max_length=200)
    amount: float = Field(gt=0, le=10_000_000)
    invoice_id: str | None = Field(default=None, max_length=40)


class Decision(BaseModel):
    approve: bool
    reason: str = Field(default="", max_length=200)


def create_app():
    svc = Service("insurance"); app, store = svc.app, svc.store

    def policy_of(pid):
        ps = [x for x in store.find("policies") if x["patient_id"] == pid and x["status"] == "active"]
        return ps[-1] if ps else None

    def used(pid):
        return sum(c["payable"] for c in store.find("claims") if c["patient_id"] == pid and c["status"] == "approved")

    @app.post("/v1/policies", status_code=201)
    def add_policy(b: PolicyIn, p: Principal = Depends(MANAGE)):
        pid = new_id("POL"); doc = {"id": pid, **b.model_dump(), "status": "active", "created": now()}
        with store.begin() as t:
            t.insert("policies", pid, doc); t.audit(p.sub, p.role, "policy.create", f"policy/{pid}/{patient_ref(b.patient_id)}", "insurance")
        return doc

    @app.get("/v1/policies")
    def policies(patient_id: str | None = None, p: Principal = Depends(READ)):
        if p.role == "patient":
            patient_id = p.patient_id
        rows = store.find("policies")
        rows = [r for r in rows if not patient_id or r["patient_id"] == patient_id]
        for r in rows: r["remaining"] = max(0, r["coverage_limit"] - used(r["patient_id"]))
        return rows

    @app.post("/v1/claims", status_code=201)
    def claim(b: ClaimIn, p: Principal = Depends(MANAGE)):
        pol = policy_of(b.patient_id); cid = new_id("CLM")
        if not pol:
            status, payable, why = "rejected", 0.0, "No active insurance policy on file."
        else:
            remaining = pol["coverage_limit"] - used(b.patient_id); payable = round(b.amount * (1 - pol["copay_pct"] / 100), 2)
            if payable <= remaining and b.amount <= 50_000:
                status, why = "approved", f"Within cover. Patient co-pay {pol['copay_pct']:g}%."
            else:
                status, payable, why = "pending_review", 0.0, "Above automatic limit or remaining cover. A reviewer must decide."
        doc = {"id": cid, **b.model_dump(), "insurer": pol["insurer"] if pol else None, "status": status, "payable": payable, "reason": why, "created": now()}
        with store.begin() as t:
            t.insert("claims", cid, doc); t.audit(p.sub, p.role, "claim.submit", f"claim/{cid}/{patient_ref(b.patient_id)}", "insurance")
        telemetry.counter("sh.insurance.claims", status=status)
        return doc

    @app.get("/v1/claims")
    def claims(patient_id: str | None = None, p: Principal = Depends(READ)):
        if p.role == "patient":
            patient_id = p.patient_id
        elif p.role == "receptionist":
            raise AppError("AUTH_FORBIDDEN", "access denied", 403)
        return sorted([c for c in store.find("claims") if not patient_id or c["patient_id"] == patient_id], key=lambda c: c["created"], reverse=True)

    @app.post("/v1/claims/{cid}/decision")
    def decide(cid: str, b: Decision, p: Principal = Depends(require_role("administrator"))):
        c = store.get("claims", cid)
        if not c: raise AppError("NOT_FOUND", "claim not found")
        if c["status"] != "pending_review": raise AppError("DB_CONFLICT", "claim is not awaiting review", 409)
        pol = policy_of(c["patient_id"]); copay = pol["copay_pct"] if pol else 0
        doc = {**c, "status": "approved" if b.approve else "rejected", "payable": round(c["amount"] * (1 - copay / 100), 2) if b.approve else 0.0, "reason": b.reason or ("Approved by reviewer." if b.approve else "Rejected by reviewer.")}
        with store.begin() as t:
            t.update("claims", cid, doc); t.audit(p.sub, p.role, "claim.decide", f"claim/{cid}", "insurance")
        telemetry.counter("sh.insurance.claims", status=doc["status"])
        return doc

    return svc.register()
