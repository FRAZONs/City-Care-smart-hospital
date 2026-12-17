"""MCP-style tool layer: each tool has a typed signature, calls a microservice API with the CALLER's token (so the
service enforces role and patient scope), and is allow-listed per agent. Agents never touch databases.
`agents/mcp_server.py` exposes the same registry through the MCP protocol (FastMCP)."""
from common import telemetry
from common.client import call, ok
from common.errors import AppError

TOOLS: dict = {}
AGENT_TOOLS = {
    "concierge": {"search_slots", "book_appointment", "reschedule_appointment", "cancel_appointment", "get_patient_contact"},
    "triage": {"get_vitals", "get_allergies", "create_triage_note"},
    "clinical_docs": {"get_encounter", "get_orders", "get_results", "save_summary_draft"},
    "lab_results": {"get_result", "get_reference_range", "notify_doctor", "save_explanation_draft"},
    "pharmacy_safety": {"get_prescription", "get_allergies", "check_stock"},
    "billing_insurance": {"get_invoice", "get_charges", "precheck_claim"},
    "operations": {"query_metrics", "get_occupancy", "get_waiting_times", "get_stock_alerts", "get_appointment_stats"},
}


def tool(fn):
    TOOLS[fn.__name__] = fn
    return fn


def run_tool(agent: str, name: str, ctx: dict, **args):
    if name not in AGENT_TOOLS.get(agent, ()):
        raise AppError("GUARDRAIL_BLOCKED", f"tool {name} not allowed for {agent}", 403)
    status = "ok"; t0 = __import__("time").time()
    try:
        with telemetry.span("tool.call", tool=name, agent=agent):
            return TOOLS[name](ctx, **args)
    except Exception:
        status = "error"; raise


def _c(ctx, svc, method, path, json=None):
    return ok(call(svc, method, path, json=json, token=ctx.get("token")))


@tool
def search_slots(ctx, department: str, date: str): return _c(ctx, "appointment", "GET", f"/v1/slots/search?department={department}&date={date}")


@tool
def book_appointment(ctx, doctor_id: str, slot: str, patient_id: str, confirmed: bool):
    if not confirmed:
        raise AppError("VALIDATION_ERROR", "patient confirmation required", 422)  # enforced in the tool, not the prompt
    return _c(ctx, "appointment", "POST", "/v1/appointments", {"patient_id": patient_id, "doctor_id": doctor_id, "slot": slot, "channel": "agent"})


@tool
def reschedule_appointment(ctx, appointment_id: str, slot: str, confirmed: bool):
    if not confirmed:
        raise AppError("VALIDATION_ERROR", "patient confirmation required", 422)
    return _c(ctx, "appointment", "PUT", f"/v1/appointments/{appointment_id}", {"action": "reschedule", "slot": slot})


@tool
def cancel_appointment(ctx, appointment_id: str, confirmed: bool):
    if not confirmed:
        raise AppError("VALIDATION_ERROR", "patient confirmation required", 422)
    return _c(ctx, "appointment", "PUT", f"/v1/appointments/{appointment_id}", {"action": "cancel"})


@tool
def get_patient_contact(ctx, patient_id: str): return _c(ctx, "patient", "GET", f"/v1/patients/{patient_id}/contact")


@tool
def get_vitals(ctx, encounter_id: str): return _c(ctx, "emr", "GET", f"/v1/encounters/{encounter_id}")["vitals"]


@tool
def get_allergies(ctx, patient_id: str): return _c(ctx, "emr", "GET", f"/v1/patients/{patient_id}/allergies")["allergies"]


@tool
def create_triage_note(ctx, patient_ref: str, urgency: str, department: str): return {"patient_ref": patient_ref, "urgency": urgency, "department": department}


@tool
def get_encounter(ctx, encounter_id: str): return _c(ctx, "emr", "GET", f"/v1/encounters/{encounter_id}")


@tool
def get_orders(ctx, encounter_id: str): return _c(ctx, "emr", "GET", f"/v1/encounters/{encounter_id}/orders")


@tool
def get_results(ctx, order_id: str): return _c(ctx, "lab", "GET", f"/v1/lab/orders/{order_id}")


@tool
def save_summary_draft(ctx, encounter_id: str, text: str, sources: list):
    return _c(ctx, "emr", "POST", f"/v1/encounters/{encounter_id}/summary", {"text": text, "sources": sources})


@tool
def get_result(ctx, order_id: str): return _c(ctx, "lab", "GET", f"/v1/lab/orders/{order_id}")


@tool
def get_reference_range(ctx, test: str): return _c(ctx, "lab", "GET", f"/v1/lab/reference-ranges/{test}")


@tool
def notify_doctor(ctx, doctor_id: str, template: str):
    return _c(ctx, "notification", "POST", "/v1/notifications", {"recipient_ref": doctor_id, "channel": "sms", "template": template})


@tool
def save_explanation_draft(ctx, order_id: str, text: str): return {"order_id": order_id, "status": "draft", "text": text}


@tool
def get_prescription(ctx, prescription_id: str): return _c(ctx, "pharmacy", "GET", f"/v1/pharmacy/prescriptions/{prescription_id}")


@tool
def check_stock(ctx, drug_id: str): return _c(ctx, "pharmacy", "GET", f"/v1/stock?drug_id={drug_id}")


@tool
def get_invoice(ctx, invoice_id: str): return _c(ctx, "billing", "GET", f"/v1/invoices/{invoice_id}")


@tool
def get_charges(ctx, patient_id: str): return _c(ctx, "billing", "GET", f"/v1/charges?patient_id={patient_id}")


@tool
def precheck_claim(ctx, invoice_id: str, documents: list):
    return _c(ctx, "billing", "POST", "/v1/claims/precheck", {"invoice_id": invoice_id, "documents": documents})


@tool
def query_metrics(ctx, prefix: str = "sh."): return [m for m in _c(ctx, "emr", "GET", "/metrics") if m["metric"].startswith(prefix)]


@tool
def get_occupancy(ctx): return _c(ctx, "bed_ward", "GET", "/v1/occupancy")


@tool
def get_waiting_times(ctx): return [m for m in _c(ctx, "emr", "GET", "/metrics") if m["metric"] == "sh.opd.wait_ms"]


@tool
def get_stock_alerts(ctx): return [s for s in _c(ctx, "pharmacy", "GET", "/v1/stock") if s["stock"] <= s["reorder_level"]]


@tool
def get_appointment_stats(ctx): return _c(ctx, "appointment", "GET", "/v1/stats")
