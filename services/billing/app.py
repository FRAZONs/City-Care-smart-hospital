import os
from fastapi import Depends, Request
from pydantic import BaseModel, Field
from common import telemetry
from common.auth import Principal, check_patient_scope, require_role
from common.config import env
from common.errors import AppError
from common.logging import patient_ref
from common.service import Service
from common.store import new_id, now
from data.seed import TARIFF

REQUIRED_DOCS = ["id_proof", "insurance_card", "discharge_summary"]


class InvoiceIn(BaseModel):
    patient_id: str
    type: str = Field(default="opd", pattern="^(opd|ipd)$")


class PayIn(BaseModel):
    invoice_id: str
    amount: float = Field(gt=0)


class PrecheckIn(BaseModel):
    invoice_id: str
    documents: list[str] = []


class ChargeIn(BaseModel):
    patient_id: str
    description: str = Field(max_length=100)
    amount: float = Field(gt=0)
    code: str | None = None


def write_pdf(inv: dict) -> str:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    d = os.path.join(env("DATA_DIR", "./.data"), "invoices"); os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{inv['id']}.pdf")
    c = canvas.Canvas(path, pagesize=A4); y = 800
    c.setFont("Helvetica-Bold", 14); c.drawString(50, y, f"CityCare Hospital (synthetic) - Invoice {inv['id']}"); y -= 30
    c.setFont("Helvetica", 10)
    for l in inv["lines"]:
        c.drawString(50, y, f"{l['code'] or 'NO-CODE':10} {l['description']:40} {l['amount']:>10.2f}"); y -= 16
    c.drawString(50, y - 10, f"TOTAL {inv['total']:.2f}"); c.save()
    return path


def create_app():
    svc = Service("billing"); app, store = svc.app, svc.store

    def charge(t, patient_id, code, desc, amount, src):
        t.insert("charges", new_id("C"), {"patient_id": patient_id, "code": code, "description": desc, "amount": amount, "status": "open", "source": src})

    @svc.consume("PatientRegistered")
    def acct(t, env):
        t.insert("accounts", env["data"]["patient_id"], {"patient_id": env["data"]["patient_id"]})

    @svc.consume("EncounterClosed")
    def consult(t, env):
        charge(t, env["data"]["patient_id"], "CONS-01", "Consultation", TARIFF["consultation"], env["event_id"])

    @svc.consume("LabResultReady")
    def lab(t, env):
        for test in env["data"].get("tests", []):
            charge(t, env["data"]["patient_id"], "LAB-01", f"Lab test {test}", TARIFF["lab_test"], env["event_id"])

    @svc.consume("MedicationDispensed")
    def meds(t, env):
        for it in env["data"]["items"]:
            charge(t, env["data"]["patient_id"], f"MED-{it['drug_id']}", f"Medicine {it['drug_id']} x{it['qty']}", round(it["qty"] * it["unit_price"], 2), env["event_id"])

    @svc.consume("PatientAdmitted")
    def adm(t, env):
        t.insert("stays", env["data"]["admission_id"], {"patient_id": env["data"]["patient_id"]})

    @svc.consume("PatientDischarged")
    def disch(t, env):
        d = env["data"]
        if d.get("cancelled"):  # saga compensation: cancelled admission voids open charges
            for c in t.find("charges", patient_id=d["patient_id"], status="open"):
                t.update("charges", c["id"], {**c, "status": "void"})
        else:
            charge(t, d["patient_id"], "BED-01", f"Bed stay {d.get('days', 1)} day(s)", TARIFF["bed_day"] * d.get("days", 1), env["event_id"])

    @app.post("/v1/charges", status_code=201)
    def add_charge(b: ChargeIn, p: Principal = Depends(require_role("billing_officer"))):
        return store.insert("charges", new_id("C"), {**b.model_dump(), "status": "open", "source": "manual"})

    @app.get("/v1/charges")
    def charges(patient_id: str, p: Principal = Depends(require_role("billing_officer", "administrator"))):
        return store.find("charges", patient_id=patient_id)

    @app.post("/v1/invoices", status_code=201)
    def invoice(b: InvoiceIn, p: Principal = Depends(require_role("billing_officer"))):
        iid = new_id("INV")
        with store.begin() as t:
            open_ = t.find("charges", patient_id=b.patient_id, status="open")
            if not open_:
                raise AppError("VALIDATION_ERROR", "no open charges", 409)
            lines = [{"charge_id": c["id"], "code": c["code"], "description": c["description"], "amount": c["amount"]} for c in open_]
            total = round(sum(l["amount"] for l in lines), 2)
            for c in open_:
                t.update("charges", c["id"], {**c, "status": "invoiced"})
            inv = t.insert("invoices", iid, {"patient_id": b.patient_id, "type": b.type, "lines": lines, "total": total, "paid": 0.0, "status": "issued", "at": now()})
            t.audit(p.sub, p.role, "invoice.create", f"invoice/{iid}/{patient_ref(b.patient_id)}", "billing")
            t.emit("InvoiceGenerated", {"invoice_id": iid, "amount": total, "patient_id": b.patient_id}, b.patient_id)
        inv["pdf"] = write_pdf(inv)
        try:
            from common.azure import blob_put
            inv["blob_url"] = blob_put(f"invoices/{iid}.pdf", open(inv["pdf"], "rb").read(), "application/pdf")
        except Exception:
            inv["blob_url"] = None
        store.update("invoices", iid, inv)
        telemetry.counter("sh.invoices.generated", type=b.type)
        return inv

    @app.get("/v1/invoices/{iid}")
    def get_invoice(iid: str, request: Request, p: Principal = Depends(require_role("billing_officer", "patient", "administrator"))):
        inv = store.get("invoices", iid)
        if not inv:
            raise AppError("NOT_FOUND", "invoice not found")
        check_patient_scope(request, p, inv["patient_id"])
        store.audit(p.sub, p.role, "invoice.read", f"invoice/{iid}/{patient_ref(inv['patient_id'])}", "billing")
        return inv

    @app.post("/v1/payments")
    def pay(b: PayIn, p: Principal = Depends(require_role("billing_officer"))):
        inv = store.get("invoices", b.invoice_id)
        if not inv:
            raise AppError("NOT_FOUND", "invoice not found")
        inv["paid"] = round(inv["paid"] + b.amount, 2)
        inv["status"] = "paid" if inv["paid"] >= inv["total"] else "partial"
        with store.begin() as t:
            t.update("invoices", inv["id"], inv)
            t.audit(p.sub, p.role, "payment.record", f"invoice/{inv['id']}", "billing")
            t.emit("PaymentReceived", {"invoice_id": inv["id"], "amount": b.amount, "patient_id": inv["patient_id"]}, inv["patient_id"])
        return inv

    @app.post("/v1/claims/precheck")
    def precheck(b: PrecheckIn, p: Principal = Depends(require_role("billing_officer"))):
        """Mock insurer rules: required documents present and every charge coded."""
        inv = store.get("invoices", b.invoice_id)
        if not inv:
            raise AppError("NOT_FOUND", "invoice not found")
        missing = [d for d in REQUIRED_DOCS if d not in b.documents]
        coding = [l["description"] for l in inv["lines"] if not l["code"]]
        return {"invoice_id": inv["id"], "ready": not missing and not coding, "missing_documents": missing, "coding_issues": coding}

    return svc.register()
