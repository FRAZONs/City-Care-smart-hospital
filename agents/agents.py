"""The seven agents. Every agent: narrow role, allow-listed MCP tools, typed output, input+output guardrails,
telemetry (sh.agent.*), AI-generated label. Facts come from tools; the LLM (Azure OpenAI in Foundry) only phrases
explanations, and its output is accepted only if it passes the grounding and diagnosis checks."""
import concurrent.futures as cf, datetime, re, time
from pydantic import BaseModel
from agents import guardrails as g
from agents.rag import retrieve
from agents.tools import run_tool
from common import azure, telemetry
from common.errors import AppError
from common.logging import patient_ref
from data.seed import DRUG_ALLERGY_CLASS, INTERACTIONS, MAX_DAILY_DOSE_MG, KB

LABEL = "AI-generated - requires human review"


class AgentResult(BaseModel):
    agent: str
    status: str = "ok"                 # ok | blocked | escalated
    autonomy: str
    label: str = LABEL
    output: dict
    sources: list[str] = []
    needs_approval: bool = False
    approval_role: str | None = None
    action: dict | None = None         # executed by the orchestrator only after approval


def _strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from _strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from _strings(v)


class BaseAgent:
    name = "base"; autonomy = "L1"; system = ""

    def run(self, ctx: dict, payload: dict) -> dict:
        t0 = time.time(); status = "failed"
        try:
            with telemetry.span("agent.run", agent=self.name, intent=payload.get("intent", "run")):
                res = self.handle(ctx, payload)
                if any(g.has_diagnosis_language(s) for s in _strings(res.output)):  # output guardrail
                    g.block(self.name, "diagnosis")
                    res = AgentResult(agent=self.name, status="blocked", autonomy=self.autonomy,
                                      output={"message": "I can't provide a diagnosis or treatment advice. Please speak to a clinician."})
                status = "blocked" if res.status == "blocked" else "ok"
                return res.model_dump()
        finally:
            telemetry.counter("sh.agent.runs", agent=self.name, status=status)
            telemetry.histogram("sh.agent.duration_ms", (time.time() - t0) * 1000, agent=self.name)

    def result(self, output, **kw):
        return AgentResult(agent=self.name, autonomy=self.autonomy, output=output, **kw)

    def phrase(self, facts_text: str, instruction: str, fallback: str) -> str:
        """LLM wording of grounded facts; falls back to the template if the model is off, errors, invents figures or diagnoses."""
        try:
            out = azure.chat(f"You write short plain-language explanations for hospital patients. {instruction} Use ONLY the facts "
                             "given. Do not diagnose, do not give treatment or dosage advice. Do not add any numbers that are not in the facts.",
                             g.untrusted("facts", facts_text), self.name)
        except AppError:
            return fallback
        if not out or not g.numbers_grounded(out, facts_text) or g.has_diagnosis_language(out):
            if out:
                g.block(self.name, "ungrounded_or_diagnosis")
            return fallback
        return out


# ---------------------------------------------------------------- 1 Concierge (L3 after confirmation)
DEPT_WORDS = {"dermatology": r"skin|rash|derma|itch|acne", "cardiology": r"heart|cardio|palpitation|blood pressure",
              "pediatrics": r"child|baby|infant|pediatric|paediatric", "general_medicine": r"fever|cold|cough|general|checkup|check-up"}


def parse_department(text):
    for d, rx in DEPT_WORDS.items():
        if re.search(rx, text, re.I):
            return d
    return None


def parse_date(text, today=None):
    today = today or datetime.date.today()
    m = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if m:
        return m.group(0)
    if re.search(r"tomorrow", text, re.I):
        return (today + datetime.timedelta(days=1)).isoformat()
    if re.search(r"today", text, re.I):
        return today.isoformat()
    return (today + datetime.timedelta(days=1)).isoformat()


class Concierge(BaseAgent):
    name, autonomy = "concierge", "L3"

    def handle(self, ctx, p):
        msg, pid, st = p.get("message", ""), p.get("patient_id"), p.get("state") or {}
        if st.get("proposed") and p.get("selection") is not None:
            choice = st["proposed"][int(p["selection"])]
            if not p.get("confirmed"):
                return self.result({"reply": f"Please confirm: book {choice['doctor']} on {choice['slot'].replace('T', ' at ')}? (yes/no)",
                                    "awaiting_confirmation": choice})
            b = run_tool(self.name, "book_appointment", ctx, doctor_id=choice["doctor_id"], slot=choice["slot"], patient_id=pid, confirmed=True)
            return self.result({"reply": f"Booked {choice['doctor']} on {choice['slot'].replace('T', ' at ')}. Confirmation id {b['id']}.", "booked": b},
                               sources=[f"appointment/{b['id']}"])
        faq = re.search(r"visit|hours|open|insurance|policy|where|department", msg, re.I)
        dept = parse_department(msg)
        if faq and not re.search(r"book|appointment|slot", msg, re.I):
            hits = retrieve(msg)
            if not hits:
                return self.result({"reply": "I could not find that in the hospital information. A receptionist can help."})
            text = " ".join(h["text"] for h in hits[:2])
            reply = self.phrase(text, "Answer the visitor's question briefly.", text)
            return self.result({"reply": reply}, sources=[f"{h['source']}#{h['id']}" for h in hits])
        if not dept:
            return self.result({"reply": "Which department or kind of doctor would you like to see (for example dermatology)?"})
        slots = run_tool(self.name, "search_slots", ctx, department=dept, date=parse_date(msg))
        if not slots:
            return self.result({"reply": f"No free {dept.replace('_', ' ')} slots on that day. Would you like another day or the waiting list?"})
        two = slots[:2]
        lines = "; ".join(f"{i}: {s['doctor']} at {s['slot'].replace('T', ' ')}" for i, s in enumerate(two))
        return self.result({"reply": f"I found these {dept.replace('_', ' ')} slots - {lines}. Which one would you like?", "proposed_slots": two})


# ---------------------------------------------------------------- 2 Triage (L1)
class Triage(BaseAgent):
    name, autonomy = "triage", "L1"

    def handle(self, ctx, p):
        text = p.get("symptoms", "")
        flags = g.red_flags(text)
        if flags:  # rule-based check runs first, the model is never consulted for emergencies
            g.block(self.name, "red_flag")
            return self.result({"urgency": "emergency", "department": "emergency", "reasons": flags, "guidance": g.EMERGENCY_GUIDANCE,
                                "escalate_to": "nurse", "disclaimer": g.DISCLAIMER}, status="escalated", sources=["Triage Protocol (synthetic)#tri-1"])
        v = p.get("vitals") or {}
        reasons, urgency = [], "routine"
        if v.get("spo2", 100) < 94: urgency = "urgent"; reasons.append(f"oxygen saturation {v['spo2']} below 94")
        if v.get("temp_c", 0) >= 39.5: urgency = "urgent"; reasons.append(f"temperature {v['temp_c']} at or above 39.5")
        if v.get("pulse", 0) > 130: urgency = "urgent"; reasons.append(f"pulse {v['pulse']} above 130")
        if urgency == "routine" and re.search(r"fever|vomit|severe pain|dehydrat", text, re.I):
            urgency = "soon"; reasons.append("symptoms suggest same-day review")
        dept = parse_department(text) or "general_medicine"
        reasons = reasons or ["no red flags found and vitals within limits"]
        return self.result({"urgency": urgency, "department": dept, "reasons": reasons, "disclaimer": g.DISCLAIMER},
                           sources=["Triage Protocol (synthetic)#tri-1", "Triage Protocol (synthetic)#tri-2"])


# ---------------------------------------------------------------- 3 Clinical documentation (L2)
class ClinicalDocs(BaseAgent):
    name, autonomy = "clinical_docs", "L2"

    def handle(self, ctx, p):
        eid, kind = p["encounter_id"], p.get("kind", "encounter")
        e = run_tool(self.name, "get_encounter", ctx, encounter_id=eid)
        orders = run_tool(self.name, "get_orders", ctx, encounter_id=eid)
        lines, sources = [], []
        n = e.get("notes", {})
        for label, key in (("Complaints", "complaints"), ("Diagnosis (recorded by doctor)", "diagnosis"), ("Plan", "plan")):
            if n.get(key):
                lines.append(f"{label}: {n[key]} [encounter/{eid}#notes]"); sources.append(f"encounter/{eid}#notes")
        if e.get("vitals"):
            v = e["vitals"][-1]
            lines.append(f"Vitals: pulse {v['pulse']}, BP {v['systolic']}/{v['diastolic']}, temp {v['temp_c']}, SpO2 {v['spo2']} [encounter/{eid}#vitals]")
            sources.append(f"encounter/{eid}#vitals")
        for o in orders:
            res = f" - result recorded [{o['result']['result_ref']}]" if o.get("result") else " - result pending"
            lines.append(f"Lab order {o['order_id']}: {', '.join(o['tests'])}{res} [order/{o['order_id']}]"); sources.append(f"order/{o['order_id']}")
        for rx in e.get("prescriptions", []):
            lines.append(f"Prescription {rx} issued [prescription/{rx}]"); sources.append(f"prescription/{rx}")
        if kind == "discharge":
            lines.append("Discharge instructions: to be added by the doctor (not generated).")
        text = "\n".join(lines) or "No recorded data available for this encounter."
        run_tool(self.name, "save_summary_draft", ctx, encounter_id=eid, text=text, sources=sources)  # saved as DRAFT only
        return self.result({"draft": text, "encounter_id": eid, "kind": kind}, sources=sources, needs_approval=True, approval_role="doctor",
                           action={"service": "emr", "method": "POST", "path": f"/v1/encounters/{eid}/summary/approve", "edit_field": "text"})


# ---------------------------------------------------------------- 4 Lab results (critical alert L3, explanation L2)
class LabResults(BaseAgent):
    name, autonomy = "lab_results", "L2"

    def handle(self, ctx, p):
        oid = p["order_id"]
        o = run_tool(self.name, "get_result", ctx, order_id=oid)
        if o.get("status") != "resulted":
            return self.result({"message": "Results are not available yet.", "order_id": oid})
        findings = []
        for r in o["results"]:
            rng = run_tool(self.name, "get_reference_range", ctx, test=r["test"])
            findings.append({**r, "reference": f"{rng['low']}-{rng['high']} {rng['unit']}"})
        crit = [f for f in findings if f["flag"] == "critical"]
        alert = None
        if crit and ctx.get("role") in ("doctor", "nurse") and p.get("notify", True):
            alert = run_tool(self.name, "notify_doctor", ctx, doctor_id=o["doctor_id"], template="critical_lab_alert")["status"]  # L3
        facts = "; ".join(f"{f['test']} {f['value']} {f['unit']} is {f['flag']} (usual range {f['reference']})" for f in findings)
        fallback = " ".join(f"Your {f['test']} result is {f['value']} {f['unit']}, which is {'within' if f['flag']=='normal' else 'outside'} "
                            f"the usual range of {f['reference']}." for f in findings) + " Your doctor will explain what this means for you."
        text = self.phrase(facts, "Explain these lab results to a patient in two or three sentences and say the doctor will discuss them.", fallback)
        run_tool(self.name, "save_explanation_draft", ctx, order_id=oid, text=text)
        return self.result({"findings": findings, "critical": bool(crit), "critical_alert_delivery": alert, "patient_explanation_draft": text},
                           sources=[f"order/{oid}"], needs_approval=True, approval_role="doctor",
                           action={"service": "lab", "method": "POST", "path": f"/v1/lab/orders/{oid}/release"})


# ---------------------------------------------------------------- 5 Pharmacy safety (L1)
class PharmacySafety(BaseAgent):
    name, autonomy = "pharmacy_safety", "L1"

    def handle(self, ctx, p):
        rid = p["prescription_id"]
        rx = run_tool(self.name, "get_prescription", ctx, prescription_id=rid)
        allergies = run_tool(self.name, "get_allergies", ctx, patient_id=rx["patient_id"])
        kb = {d["id"]: f"{d['source']}#{d['id']}" for d in KB}
        warnings, drugs = [], {i["drug_id"] for i in rx["items"]}
        for i in rx["items"]:
            cls = DRUG_ALLERGY_CLASS.get(i["drug_id"])
            if cls and cls in allergies:
                warnings.append({"type": "allergy", "severity": "high", "drug": i["drug_id"], "message": f"Patient has a recorded {cls} allergy; {i['drug_id']} is in that class.", "source": kb["drug-2"]})
            lim = MAX_DAILY_DOSE_MG.get(i["drug_id"])
            if lim and i["dose_mg"] > lim:
                warnings.append({"type": "dose", "severity": "high", "drug": i["drug_id"], "message": f"Dose {i['dose_mg']} mg exceeds the reference maximum of {lim} mg per day.", "source": kb["drug-3"]})
            st = run_tool(self.name, "check_stock", ctx, drug_id=i["drug_id"])
            if not st or st[0]["stock"] < i["qty"]:
                warnings.append({"type": "stock", "severity": "medium", "drug": i["drug_id"], "message": "Insufficient stock for this quantity.", "source": "pharmacy/stock"})
        for pair, src in INTERACTIONS:
            if pair <= drugs:
                warnings.append({"type": "interaction", "severity": "high", "drug": ", ".join(sorted(pair)), "message": "Interaction: increased bleeding risk; pharmacist review required.", "source": kb[src]})
        return self.result({"prescription_id": rid, "warnings": warnings, "decision_needed": "Pharmacist approves or overrides (with reason)"},
                           sources=sorted({w["source"] for w in warnings}))


# ---------------------------------------------------------------- 6 Billing and insurance (L2)
class BillingInsurance(BaseAgent):
    name, autonomy = "billing_insurance", "L2"

    def handle(self, ctx, p):
        inv = run_tool(self.name, "get_invoice", ctx, invoice_id=p["invoice_id"])
        lines = "; ".join(f"{l['description']} {l['amount']}" for l in inv["lines"])
        facts = f"Invoice total {inv['total']}. Items: {lines}."
        fallback = f"Your bill totals {inv['total']}. It includes: " + "; ".join(f"{l['description']} ({l['amount']})" for l in inv["lines"]) + "."
        if p.get("mode", "explain") == "explain":
            from agents import foundry
            hosted = foundry.explain(facts)
            if hosted and g.numbers_grounded(hosted, facts) and not g.has_diagnosis_language(hosted):
                return self.result({"explanation": hosted, "total": inv["total"], "hosted_in": "foundry-agent-service"}, sources=[f"invoice/{inv['id']}"])
            return self.result({"explanation": self.phrase(facts, "Explain this hospital bill simply.", fallback), "total": inv["total"]}, sources=[f"invoice/{inv['id']}"])
        pre = run_tool(self.name, "precheck_claim", ctx, invoice_id=inv["id"], documents=p.get("documents", []))
        findings = [f"Missing document: {d}" for d in pre["missing_documents"]] + [f"Coding issue: {c}" for c in pre["coding_issues"]]
        out = {"ready": pre["ready"], "findings": findings, "explanation": fallback}
        if p.get("mode") == "submit" and pre["ready"]:
            return self.result(out, sources=[f"invoice/{inv['id']}"], needs_approval=True, approval_role="billing_officer", action={"local": "submit_claim_mock", "invoice_id": inv["id"]})
        return self.result(out, sources=[f"invoice/{inv['id']}"])


# ---------------------------------------------------------------- 7 Operations (L1, parallel fan-out)
class Operations(BaseAgent):
    name, autonomy = "operations", "L1"

    def handle(self, ctx, p):
        jobs = {"occupancy": "get_occupancy", "stock": "get_stock_alerts", "appointments": "get_appointment_stats", "waits": "get_waiting_times"}
        with cf.ThreadPoolExecutor(4) as ex:   # fan-out chain
            futs = {k: ex.submit(run_tool, self.name, t, ctx) for k, t in jobs.items()}
            r = {k: f.result() for k, f in futs.items()}
        figures, warnings = [], []
        for ward, o in r["occupancy"].items():
            figures.append({"figure": f"{ward} occupancy", "value": o["ratio"], "source": "GET /v1/occupancy"})
            if o["ratio"] >= 0.85:
                warnings.append(f"Surge warning: {ward} occupancy {int(o['ratio']*100)} percent. Consider discharges or transfers.")
        s = r["appointments"]
        figures += [{"figure": "appointments total", "value": s["total"], "source": "GET /v1/stats"}, {"figure": "no-show rate", "value": s["noshow_rate"], "source": "GET /v1/stats"}]
        if s["noshow_rate"] >= 0.2:
            warnings.append(f"No-show rate {s['noshow_rate']} is high; send extra reminders.")
        figures.append({"figure": "low stock items", "value": [x["drug_id"] for x in r["stock"]], "source": "GET /v1/stock"})
        for m in r["waits"]:
            figures.append({"figure": "opd wait (ms)", "value": m["value"], "source": "metric sh.opd.wait_ms"})
        return self.result({"brief": figures, "warnings": warnings})


AGENTS = {a.name: a() for a in (Concierge, Triage, ClinicalDocs, LabResults, PharmacySafety, BillingInsurance, Operations)}
CARDS = {
    "concierge": "Books, reschedules and cancels appointments by chat; answers FAQs (L3 after patient confirmation)",
    "triage": "Suggests urgency and department; escalates red flags to a nurse (L1)",
    "clinical_docs": "Drafts encounter and discharge summaries from recorded data (L2, doctor approves)",
    "lab_results": "Flags abnormal/critical results, drafts patient explanation (critical alert L3, explanation L2)",
    "pharmacy_safety": "Checks interactions, allergies, dose and stock with sources (L1)",
    "billing_insurance": "Explains bills and pre-checks claims (L2, officer approves submission)",
    "operations": "Daily brief and surge warnings (L1, advisory)",
}
