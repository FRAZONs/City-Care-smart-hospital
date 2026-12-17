"""LLM front door for the Concierge.  Language model (local Llama 3.2 via Ollama, OpenAI-style tool use is not needed:
we use JSON-mode understanding + grounded phrasing) -> LangGraph orchestrator (guardrails, approvals) -> A2A task to the
Concierge agent -> MCP-style tools -> services.  Booking itself is only ever executed after an explicit confirmation."""
import datetime, json, os, re, time
import httpx
from common import telemetry
import guard, memory

OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("CONCIERGE_MODEL", "llama3.2")
DEPTS = ["dermatology", "general_medicine", "cardiology"]  # departments that currently have a doctor on the roster
DIAGNOSIS = re.compile(r"\b(you (have|likely have|probably have|might have|suffer)|diagnos|it is (a|an) \w+ (infection|disease)|prescrib)", re.I)


def _ollama(messages, json_mode=False, max_tokens=140, timeout=60):
    body = {"model": MODEL, "messages": messages, "stream": False, "keep_alive": "30m", "options": {"temperature": 0.2 if not json_mode else 0, "num_predict": max_tokens}}
    if json_mode:
        body["format"] = "json"
    t = time.time()
    try:
        r = httpx.post(f"{OLLAMA}/api/chat", json=body, timeout=timeout); r.raise_for_status()
    except Exception as e:
        telemetry.counter("sh.model.errors", model=MODEL, error=type(e).__name__); raise
    telemetry.histogram("sh.model.latency_ms", (time.time() - t) * 1000, model=MODEL, mode="json" if json_mode else "text")
    telemetry.counter("sh.model.calls", model=MODEL)
    return r.json()["message"]["content"].strip()


def understand(message: str, depts=None) -> dict:
    depts = depts or DEPTS
    """LLM step 1: turn free text into a structured intent. Output is validated, never trusted blindly."""
    today = datetime.date.today().isoformat()
    sys = (f"You are the intake model of CityCare hospital's concierge. Today is {today}. Reply with ONLY JSON: "
           '{"intent":"book|faq|symptoms|greeting|other","department":null,"date":null}. '
           f"department must be one of {depts} or null. Map skin, rash, acne, hair -> dermatology; heart, chest check-up, blood pressure -> cardiology; "
           "child, baby, kid -> " + ("pediatrics" if "pediatrics" in depts else "general_medicine") + "; fever, cold, general check-up, doctor visit -> general_medicine. "
           'date is "today", "tomorrow" or YYYY-MM-DD or null. intent "symptoms" = the person describes urgent symptoms (chest pain, breathlessness, bleeding, fainting). '
           'intent "faq" = questions about visiting hours, insurance, policies, location. Never add other text.')
    raw = _ollama([{"role": "system", "content": sys}, {"role": "user", "content": message}], json_mode=True, max_tokens=70)
    d = json.loads(raw)
    intent = d.get("intent") if d.get("intent") in {"book", "faq", "symptoms", "greeting", "other"} else "other"
    dept = d.get("department") if d.get("department") in depts else None
    date = d.get("date") if isinstance(d.get("date"), str) and re.fullmatch(r"today|tomorrow|\d{4}-\d{2}-\d{2}", d.get("date") or "") else None
    return {"intent": intent, "department": dept, "date": date}


KEYWORDS = {"dermatology": r"skin|rash|acne|itch|hair|eczema|derma", "cardiology": r"heart|cardio|chest check|blood pressure|bp\b|palpitation",
            "pediatrics": r"child|baby|kid|infant|toddler|pediatric|paediatric", "general_medicine": r"fever|cold|cough|flu|general|check-?up|headache|stomach|doctor visit"}
URGENT = re.compile(r"chest pain|can'?t breathe|cannot breathe|breathless|shortness of breath|bleeding|faint|unconscious|stroke|seizure|suicid|overdose", re.I)


def rules_understand(message: str, depts=None) -> dict:
    """Rule-based fallback used whenever the language model is unreachable. Same output shape as understand()."""
    depts = depts or DEPTS; m = message.lower()
    if URGENT.search(m): return {"intent": "symptoms", "department": None, "date": None}
    dept = next((d for d, rx in KEYWORDS.items() if re.search(rx, m) and (d in depts or (d == "pediatrics" and "general_medicine" in depts))), None)
    if dept == "pediatrics" and "pediatrics" not in depts: dept = "general_medicine"
    date = "today" if re.search(r"\btoday\b|\bnow\b", m) else "tomorrow" if re.search(r"\btomorrow\b", m) else (re.search(r"\d{4}-\d{2}-\d{2}", m) or [None])[0]
    if re.search(r"\b(hours?|visiting|insurance|policy|policies|location|address|parking|where)\b", m) and not dept: intent = "faq"
    elif re.search(r"\b(book|appointment|see a|need a|schedule|consult|slot|again|same)\b", m) or dept: intent = "book"
    elif re.search(r"^(hi|hello|hey|good (morning|afternoon|evening)|namaste)\b", m.strip()): intent = "greeting"
    else: intent = "other"
    return {"intent": intent, "department": dept, "date": date}


def welcome_back(f: dict) -> str:
    if f.get("last_department"):
        who = f" with {f['last_doctor']}" if f.get("last_doctor") else ""
        return f"Welcome back. Last time you booked {f['last_department'].replace('_', ' ')}{who}. "
    return ""


def phrase(facts: str, goal: str, allow_text: str = "") -> str | None:
    """LLM step 2: write a short friendly reply from FACTS ONLY. Rejected if it adds numbers or diagnosis language."""
    sys = ("You are CityCare's friendly hospital concierge. Write at most two short sentences in plain language. Use ONLY the facts given. "
           "Never diagnose, never give medical advice, never invent names, times or numbers.")
    out = _ollama([{"role": "system", "content": sys}, {"role": "user", "content": f"Goal: {goal}\nFacts: {facts}"}], max_tokens=90)
    nums = set(re.findall(r"\d+", out)); known = set(re.findall(r"\d+", facts + allow_text))
    if not out or DIAGNOSIS.search(out) or not nums <= known:
        telemetry.counter("sh.model.wording_rejected", feature="concierge")
        return None
    return out


def chat(gw, headers: dict, body: dict, user: str = "anon") -> dict:
    t0 = time.time(); llm = {"model": MODEL, "provider": "Ollama (local)", "steps": []}
    msg, refusal = guard.check(body.get("message", ""), "concierge", "patient"); payload = dict(body); payload["message"] = msg
    facts = memory.facts(user); recalled = []
    if refusal:  # prompt-injection guardrail: never reaches a model or a tool
        return {"status": "ok", "agent": "guardrail", "session_id": body.get("session_id"), "llm": {**llm, "guardrail": "prompt_injection", "total_ms": 0},
                "result": {"agent": "guardrail", "status": "ok", "autonomy": "L1", "label": "Blocked by safety guardrail", "output": {"reply": refusal}},
                "pipeline": [("Guardrail", "Instruction-override attempt detected. Nothing was sent to the model or any service")], "memory": {"recalled": []}}
    selection_turn = body.get("selection") is not None  # slot pick / confirmation: deterministic path, no model in the way
    if not selection_turn:
        try:
            try:  # only departments that currently have a doctor on the roster
                dl = gw.get("/doctor_staff/v1/doctors", headers=headers).json(); depts = sorted({d["department"] for d in dl}) or DEPTS
            except Exception:
                depts = DEPTS
            t = time.time(); u = understand(msg, depts); llm.update(u); llm["understood_ms"] = int((time.time() - t) * 1000)
            llm["steps"].append(f"Model understood: intent={u['intent']}, department={u['department'] or '-'}, date={u['date'] or '-'}")
        except Exception as e:  # model offline: predefined rules take over, same output shape
            llm["error"] = type(e).__name__; llm["fallback"] = "rules"; u = rules_understand(msg, depts); llm.update(u)
            llm["steps"].append(f"Model unavailable. Rule-based understanding used: intent={u['intent']}, department={u['department'] or '-'}"); telemetry.counter("sh.model.fallback_used", feature="concierge")
        again = re.search(r"\b(again|same|last time|usual|another)\b", msg, re.I)
        if not u["department"] and facts.get("last_department") and (again or u["intent"] == "book"):
            u["department"] = facts["last_department"]; llm["department"] = u["department"]; recalled.append(f"Using your last department: {u['department'].replace('_', ' ')}")
        if u["department"] and u["intent"] in ("book", "other"):
            payload["message"] = f"I need a {u['department'].replace('_', ' ')} doctor {u['date'] or 'tomorrow'}"
            if llm.get("fallback"): llm["intent"] = "book"
    if llm.get("fallback") and llm.get("intent") == "greeting" and not selection_turn:
        hi = welcome_back(facts) + "Hello, I am the CityCare concierge. I can book an appointment, answer questions about visiting hours and departments, or check how urgent symptoms are. How can I help?"
        memory.remember(user, "concierge", msg, hi)
        return {"status": "ok", "agent": "concierge", "session_id": body.get("session_id"), "llm": {**llm, "total_ms": int((time.time() - t0) * 1000)},
                "result": {"agent": "concierge", "status": "ok", "autonomy": "L3", "label": "Rule-based reply - model offline", "output": {"reply": hi}},
                "pipeline": [("Rules", llm["steps"][0]), ("Reply", "Greeting from predefined rules")], "memory": {"recalled": recalled}}
    if llm.get("intent") in ("greeting", "other") and not llm.get("department") and not selection_turn and llm.get("error") is None:
        try:  # small talk needs no tools: the model answers, still bounded by the same safety prompt
            nice = phrase("The visitor said: " + msg[:200] + ". You can help them book an appointment, answer questions about visiting hours and departments, or check symptoms urgency.", "Greet them warmly and ask how you can help today.")
            if nice:
                nice = welcome_back(facts) + nice; memory.remember(user, "concierge", msg, nice)
                llm["total_ms"] = int((time.time() - t0) * 1000)
                return {"status": "ok", "agent": "concierge", "session_id": body.get("session_id"), "correlation_id": None, "llm": llm,
                        "result": {"agent": "concierge", "status": "ok", "autonomy": "L3", "label": "AI-generated - requires human review", "output": {"reply": nice}},
                        "pipeline": [("Language model", llm["steps"][0]), ("Reply", "Small talk answered by the model, no tools needed")]}
        except Exception:
            pass
    r = gw.post("/orchestrator/v1/chat", headers=headers, json=payload)
    j = r.json()
    if r.status_code >= 400:
        return {"_status": r.status_code, **j}
    out = (j.get("result") or {}).get("output") or {}
    j["agent_reply"] = out.get("reply")
    j["pipeline"] = [("Language model", llm.get("steps", ["Skipped: confirming a choice is deterministic"])[0] if llm.get("steps") else "Skipped: confirming a choice is deterministic"),
                     ("Orchestrator", f"LangGraph run, guardrails passed, routed to {j.get('agent')}"),
                     ("A2A task", f"POST /a2a/{j.get('agent')}/tasks with the caller's token"),
                     ("Tools", "search_slots" if out.get("proposed_slots") else "book_appointment" if out.get("booked") else "retrieve (RAG)" if out.get("reply") and j.get("agent") == "concierge" and not out.get("awaiting_confirmation") else "confirmation gate")]
    # LLM step 2: grounded wording for slot proposals and FAQ answers
    if llm.get("error") is None and not selection_turn and out.get("reply") and (out.get("proposed_slots") or llm.get("intent") == "faq"):
        try:
            t = time.time()
            facts = out["reply"] if llm.get("intent") == "faq" else "; ".join(f"{s['doctor']} on {s['slot'].replace('T', ' at ')}" for s in out["proposed_slots"])
            goal = "Answer the visitor's question." if llm.get("intent") == "faq" else "Offer these appointment times and ask which one they prefer."
            nice = phrase(facts, goal)
            llm["phrased_ms"] = int((time.time() - t) * 1000); llm["grounded"] = bool(nice)
            if nice:
                out["reply"] = nice; j["pipeline"].append(("Language model", "Wrote the reply from tool results only, checked against the data"))
        except Exception:
            llm["grounded"] = False
    b = out.get("booked")
    if b:
        mm = re.match(r"Booked (.+?) on ", out.get("reply") or "")
        for k, v in (("last_department", b.get("department") or llm.get("department") or facts.get("last_department")), ("last_doctor", mm.group(1) if mm else None), ("last_slot", b.get("slot")), ("last_booking_id", b.get("id"))):
            if v: memory.set_fact(user, k, v)
        telemetry.counter("sh.memory.facts_written", feature="concierge")
    elif llm.get("department"): memory.set_fact(user, "last_department", llm["department"]) if llm.get("intent") == "book" and out.get("proposed_slots") else None
    memory.remember(user, "concierge", msg, out.get("reply") or "")
    if recalled: j["pipeline"].insert(0, ("Memory", "; ".join(recalled))); telemetry.counter("sh.memory.recalls", feature="concierge")
    j["memory"] = {"recalled": recalled}
    llm["total_ms"] = int((time.time() - t0) * 1000)
    telemetry.histogram("sh.chat.latency_ms", llm["total_ms"], feature="concierge")
    telemetry.counter("sh.chat.requests", feature="concierge", intent=llm.get("intent") or ("selection" if selection_turn else "none"))
    j["llm"] = llm
    return j


def warm():
    try: _ollama([{"role": "user", "content": "ok"}], max_tokens=2, timeout=120)
    except Exception: pass
