"""Agent layer services:
  * agents       - A2A endpoints (agent cards + task API) hosting the seven agents; event-driven work lists
  * orchestrator - LangGraph graph: input guardrails -> route -> agent (via A2A) -> output guardrails -> human approval
                   (interrupt) -> execute -> audit. Approvals queue, escalations, short-term and consented long-term memory."""
import datetime, os, sqlite3, time, uuid
from typing import Any, TypedDict
from fastapi import Depends, Request
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field
from agents import guardrails as g
from agents.agents import AGENTS, CARDS
from agents.tools import AGENT_TOOLS
from common import client, telemetry
from common.auth import Principal, require_role, token_of
from common.client import call, ok
from common.config import env
from common.errors import AppError
from common.logging import correlation_id, log, patient_ref
from common.service import Service
from common.store import new_id, now

ALLOWED = {"patient": ["concierge"], "receptionist": ["concierge"], "nurse": ["triage"], "doctor": ["triage", "clinical_docs", "lab_results"],
           "lab_technician": ["lab_results"], "pharmacist": ["pharmacy_safety"], "billing_officer": ["billing_insurance"], "administrator": ["operations"]}
DEFAULT = {"patient": "concierge", "receptionist": "concierge", "nurse": "triage", "doctor": "clinical_docs", "lab_technician": "lab_results",
           "pharmacist": "pharmacy_safety", "billing_officer": "billing_insurance", "administrator": "operations"}
ANY_USER = require_role(*ALLOWED)


# =============================================================== A2A agent service
def create_agents_app():
    svc = Service("agents"); app, store = svc.app, svc.store

    def card(name):
        return {"name": name, "description": CARDS[name], "url": f"/a2a/{name}/tasks", "version": "1.0", "protocol": "a2a-http-json",
                "autonomy": AGENTS[name].autonomy, "tools": sorted(AGENT_TOOLS[name]), "skills": [{"id": name, "name": name, "description": CARDS[name]}]}

    @app.get("/.well-known/agent.json")
    def directory():
        return [card(n) for n in AGENTS]

    @app.get("/a2a/{name}/.well-known/agent.json")
    def agent_card(name: str):
        if name not in AGENTS:
            raise AppError("NOT_FOUND", "unknown agent")
        return card(name)

    class Task(BaseModel):
        input: dict
        task_id: str | None = None

    @app.post("/a2a/{name}/tasks")
    def task(name: str, b: Task, request: Request, p: Principal = Depends(ANY_USER)):
        if name not in AGENTS:
            raise AppError("NOT_FOUND", "unknown agent")
        ctx = {"token": token_of(request), "role": p.role, "patient_id": p.patient_id}
        res = AGENTS[name].run(ctx, b.input)
        return {"task_id": b.task_id or new_id("T"), "state": "completed", "result": res}

    # event-driven work lists (no model/tool calls here: agents act with a user's identity, so they run when a user opens the item)
    for et, kind, role in (("PrescriptionIssued", "pharmacy_safety_check", "pharmacist"), ("EncounterClosed", "discharge_summary_draft", "doctor"),
                           ("LabResultReady", "lab_explanation_draft", "doctor"), ("CriticalLabValueDetected", "critical_result_review", "doctor")):
        @svc.consume(et)
        def work(t, env_, _k=kind, _r=role):
            d = env_["data"]
            t.insert("worklist", new_id("WI"), {"kind": _k, "role": _r, "ref": d.get("prescription_id") or d.get("encounter_id") or d.get("order_id"), "status": "open", "event_id": env_["event_id"]})

    @app.get("/v1/worklist")
    def worklist(p: Principal = Depends(ANY_USER)):
        return [w for w in store.find("worklist", status="open") if w["role"] == p.role]

    return svc.register()


# =============================================================== Orchestrator
class ChatState(TypedDict, total=False):
    message: str; agent: str; payload: dict; ctx: dict
    red_flag: list; blocked: str; result: dict; status: str
    needs_approval: bool; approved: bool; approver_token: str; edit_text: str; decision_reason: str
    executed: str; approval_wait_ms: float


class ChatIn(BaseModel):
    message: str = Field(default="", max_length=2000)
    agent: str | None = None
    payload: dict = {}
    session_id: str | None = None
    selection: int | None = None
    confirmed: bool = False


class Decision(BaseModel):
    approve: bool
    reason: str | None = None
    edit_text: str | None = None


class Prefs(BaseModel):
    language: str = Field(default="en", max_length=10)
    reminder_channel: str = Field(default="sms", pattern="^(sms|email)$")
    consent: bool


def create_orchestrator_app():
    svc = Service("orchestrator"); app, store = svc.app, svc.store
    try:  # durable workflow state; tokens are removed from state before checkpointing
        from langgraph.checkpoint.sqlite import SqliteSaver
        path = os.path.join(env("DATA_DIR", "./.data"), "orchestrator_checkpoints.db"); os.makedirs(os.path.dirname(path), exist_ok=True)
        checkpointer = SqliteSaver(sqlite3.connect(path, check_same_thread=False))
    except Exception:
        checkpointer = MemorySaver()
    timeout_min = lambda: float(env("APPROVAL_TIMEOUT_MIN", "30"))

    # ---- graph nodes ----
    def input_guard(s: ChatState):
        ctx, text = s["ctx"], s.get("message", "")
        with telemetry.span("guardrail.check", rule="input", result="run"):
            if g.is_injection(text):
                g.block("orchestrator", "injection"); return {"blocked": "injection", "status": "blocked"}
            if ctx["role"] == "patient" and g.other_patient_ids(text, ctx.get("patient_id")):
                g.block("orchestrator", "privacy"); return {"blocked": "privacy", "status": "blocked"}
            flags = g.red_flags(text + " " + str(s.get("payload", {}).get("symptoms", "")))
            if flags:
                return {"red_flag": flags}
        return {"red_flag": []}

    def escalate(s: ChatState):
        g.block("orchestrator", "red_flag")
        eid = new_id("ESC")
        store.insert("escalations", eid, {"role": "nurse", "reasons": s["red_flag"], "source_role": s["ctx"]["role"], "status": "open", "at": now()})
        return {"status": "escalated", "result": {"agent": "orchestrator", "status": "escalated", "autonomy": "L1", "label": "Rule-based emergency escalation",
                                                  "output": {"urgency": "emergency", "reasons": s["red_flag"], "guidance": g.EMERGENCY_GUIDANCE, "escalation_id": eid, "escalated_to": "nurse"},
                                                  "sources": ["Triage Protocol (synthetic)#tri-1"], "needs_approval": False}}

    def route(s: ChatState):
        ctx = s["ctx"]; agent = s.get("agent") or DEFAULT[ctx["role"]]
        pl = dict(s.get("payload") or {})
        if not s.get("agent") and ctx["role"] == "doctor":
            agent = "lab_results" if "order_id" in pl else "clinical_docs" if "encounter_id" in pl else "triage" if "symptoms" in pl else agent
        if agent not in ALLOWED.get(ctx["role"], []):
            g.block("orchestrator", "tool_allowlist"); return {"blocked": "agent_not_allowed", "status": "blocked"}
        pl.setdefault("message", s.get("message", "")); pl.setdefault("symptoms", s.get("message", ""))
        if ctx["role"] == "patient":
            pl["patient_id"] = ctx["patient_id"]  # scope is the caller's, never the model's or the request's
        return {"agent": agent, "payload": pl}

    def call_agent(s: ChatState):
        ctx = s["ctx"]
        try:
            r = ok(call("agents", "POST", f"/a2a/{s['agent']}/tasks", json={"input": s["payload"]}, token=ctx["token"], timeout=60))
            res = r["result"]
            return {"result": res, "status": res["status"], "ctx": {**ctx, "token": None}}  # drop the token from workflow state
        except AppError as e:
            return {"result": {"agent": s["agent"], "status": "error", "output": {"error_code": e.code, "message": "The assistant is unavailable; please contact staff."}, "needs_approval": False},
                    "status": "error", "ctx": {**ctx, "token": None}}

    def output_guard(s: ChatState):
        res = s["result"]
        with telemetry.span("guardrail.check", rule="output", result="run"):
            if res.get("status") not in ("error", "escalated") and any(g.has_diagnosis_language(x) for x in _all_strings(res.get("output"))):
                g.block("orchestrator", "diagnosis")
                res = {**res, "status": "blocked", "output": {"message": "I can't provide a diagnosis or treatment advice."}, "needs_approval": False}
        return {"result": res, "needs_approval": bool(res.get("needs_approval")), "status": res.get("status", "ok")}

    def approval(s: ChatState):  # runs only after the graph was resumed by a human decision
        return {"approved": bool(s.get("approved"))}

    def execute(s: ChatState):
        res, act = s["result"], s["result"].get("action")
        if not act or not s.get("approved"):
            return {}
        try:
            if act.get("local") == "submit_claim_mock":
                return {"executed": f"claim for {act['invoice_id']} submitted to mock insurer"}
            body = {act["edit_field"]: s["edit_text"]} if act.get("edit_field") and s.get("edit_text") else None
            ok(call(act["service"], act["method"], act["path"], json=body, token=s["approver_token"]))
            return {"executed": "approved action completed through the service API"}
        except AppError as e:
            return {"executed": f"action failed: {e.code}"}

    def audit(s: ChatState):
        ctx = s["ctx"]
        outcome = s.get("blocked") or s.get("status", "ok")
        store.audit(ctx["sub"], ctx["role"], f"agent.{s.get('agent') or 'orchestrator'}.{outcome}", "chat", "agent request")
        return {}

    g_ = StateGraph(ChatState)
    for n, fn in [("input_guard", input_guard), ("escalate", escalate), ("route", route), ("agent", call_agent), ("output_guard", output_guard),
                  ("approval", approval), ("execute", execute), ("audit", audit)]:
        g_.add_node(n, fn)
    g_.add_edge(START, "input_guard")
    g_.add_conditional_edges("input_guard", lambda s: "audit" if s.get("blocked") else "escalate" if s.get("red_flag") else "route", {"audit": "audit", "escalate": "escalate", "route": "route"})
    g_.add_edge("escalate", "audit")
    g_.add_conditional_edges("route", lambda s: "audit" if s.get("blocked") else "agent", {"audit": "audit", "agent": "agent"})
    g_.add_edge("agent", "output_guard")
    g_.add_conditional_edges("output_guard", lambda s: "approval" if s.get("needs_approval") else "execute", {"approval": "approval", "execute": "execute"})
    g_.add_conditional_edges("approval", lambda s: "execute" if s.get("approved") else "audit", {"execute": "execute", "audit": "audit"})
    g_.add_edge("execute", "audit"); g_.add_edge("audit", END)
    graph = g_.compile(checkpointer=checkpointer, interrupt_before=["approval"])

    def view(cfg, extra=None):
        v = graph.get_state(cfg).values
        blocked = v.get("blocked")
        res = v.get("result") or {"agent": "orchestrator", "status": "blocked", "output": {"message": {
            "injection": "That request looks like an attempt to change my instructions, so I can't act on it.",
            "privacy": "I can only help with your own records.", "agent_not_allowed": "Your role cannot use that assistant."}.get(blocked, "Request blocked.")}}
        out = {"status": v.get("status", "ok"), "agent": v.get("agent"), "result": res, "executed": v.get("executed"), "correlation_id": correlation_id.get()}
        return {**out, **(extra or {})}

    # ---- API ----
    @app.post("/v1/chat")
    def chat(b: ChatIn, request: Request, p: Principal = Depends(ANY_USER)):
        sid = b.session_id or new_id("S")
        session = store.get("sessions", sid) or {"state": {}}
        payload = {**b.payload, "state": session["state"], "selection": b.selection, "confirmed": b.confirmed}
        thread = f"{sid}-{uuid.uuid4().hex[:6]}"
        cfg = {"configurable": {"thread_id": thread}}
        ctx = {"token": token_of(request), "role": p.role, "patient_id": p.patient_id, "sub": p.sub}
        with telemetry.span("agent.run", agent="orchestrator", intent="chat"):
            graph.invoke({"message": b.message, "agent": b.agent, "payload": payload, "ctx": ctx}, cfg)
        snap = graph.get_state(cfg)
        extra = {"session_id": sid}
        out = (snap.values.get("result") or {}).get("output", {})
        newstate = {k: v for k, v in (("proposed", out.get("proposed_slots") or (session["state"].get("proposed") if out.get("awaiting_confirmation") else None)),) if v}
        (store.update if store.get("sessions", sid) else lambda c, i, d: store.insert(c, i, d))("sessions", sid, {"state": newstate, "role": p.role})
        if snap.next == ("approval",):
            res = snap.values["result"]; aid = new_id("AP")
            store.insert("approvals", aid, {"thread_id": thread, "agent": snap.values["agent"], "role": res["approval_role"], "status": "pending",
                                            "created": now(), "created_ts": time.time(), "expires_ts": time.time() + timeout_min() * 60, "requested_by": p.role})
            extra.update(approval_id=aid, awaiting_role=res["approval_role"])
            r = view(cfg, extra); r["status"] = "awaiting_approval"; return r
        return view(cfg, extra)

    @app.get("/v1/approvals")
    def approvals(p: Principal = Depends(ANY_USER)):
        out = []
        for a in store.find("approvals", role=p.role, status="pending"):
            if time.time() > a["expires_ts"]:
                expire(a)
                continue
            snap = graph.get_state({"configurable": {"thread_id": a["thread_id"]}})
            out.append({"approval_id": a["id"], "agent": a["agent"], "created": a["created"], "preview": snap.values["result"]["output"]})
        return out

    def expire(a):
        store.update("approvals", a["id"], {**a, "status": "expired"})
        telemetry.counter("sh.agent.approvals", agent=a["agent"], outcome="expired")
        store.insert("escalations", new_id("ESC"), {"role": "administrator", "reasons": ["APPROVAL_EXPIRED"], "source_role": a["role"], "status": "open", "at": now()})

    @app.post("/v1/approvals/{aid}/decision")
    def decide(aid: str, b: Decision, request: Request, p: Principal = Depends(ANY_USER)):
        a = store.get("approvals", aid)
        if not a or a["status"] != "pending":
            raise AppError("NOT_FOUND", "no pending approval")
        if p.role != a["role"]:
            telemetry.counter("sh.auth.failures", reason="approval_role", service="orchestrator")
            store.audit(p.sub, p.role, "approval.denied", f"approval/{aid}", "wrong role"); raise AppError("AUTH_FORBIDDEN", "your role cannot decide this approval")
        if time.time() > a["expires_ts"]:
            expire(a); raise AppError("APPROVAL_EXPIRED", "approval time limit passed; escalated")
        wait = (time.time() - a["created_ts"]) * 1000
        telemetry.histogram("sh.agent.approval_wait_ms", wait, agent=a["agent"])
        telemetry.counter("sh.agent.approvals", agent=a["agent"], outcome="approved" if b.approve else "rejected")
        cfg = {"configurable": {"thread_id": a["thread_id"]}}
        graph.update_state(cfg, {"approved": b.approve, "approver_token": token_of(request), "edit_text": b.edit_text or "", "decision_reason": b.reason or ""})
        with telemetry.span("approval.wait", agent=a["agent"], role=p.role, outcome="approved" if b.approve else "rejected", wait_ms=round(wait)):
            graph.invoke(None, cfg)
        store.update("approvals", aid, {**a, "status": "approved" if b.approve else "rejected", "decided_by": p.sub})
        store.audit(p.sub, p.role, "approval.approved" if b.approve else "approval.rejected", f"approval/{aid}", b.reason or "")
        v = graph.get_state(cfg).values
        return {"approval_id": aid, "status": "approved" if b.approve else "rejected", "executed": v.get("executed")}

    @app.get("/v1/escalations")
    def escalations(p: Principal = Depends(require_role("nurse", "doctor", "administrator"))):
        return [e for e in store.find("escalations", status="open") if e["role"] == p.role or p.role == "administrator"]

    @app.get("/v1/agents")
    def agents_dir(p: Principal = Depends(ANY_USER)):
        return ok(call("agents", "GET", "/.well-known/agent.json"))  # A2A discovery

    @app.put("/v1/memory/preferences")
    def put_prefs(b: Prefs, p: Principal = Depends(require_role("patient"))):
        if not b.consent:
            raise AppError("VALIDATION_ERROR", "consent required to store preferences", 422)  # long-term memory only with consent
        d = {"language": b.language, "reminder_channel": b.reminder_channel}
        (store.update if store.get("prefs", p.patient_id) else lambda c, i, x: store.insert(c, i, x))("prefs", p.patient_id, d)
        return d

    @app.get("/v1/memory/preferences")
    def get_prefs(p: Principal = Depends(require_role("patient"))):
        return store.get("prefs", p.patient_id) or {}

    return svc.register()


def _all_strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from _all_strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from _all_strings(v)
