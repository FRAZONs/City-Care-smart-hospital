"""Staff assistant for doctors, receptionists and administrators.
Language model (local Llama 3.2 via Ollama) picks ONE tool and its arguments -> code validates them against the caller's role
-> the tool calls the platform services through the gateway with the CALLER'S OWN token (so each service enforces role and
scope) -> the model words a short answer from the tool results only. Medicine answers are reference information, never orders."""
import datetime, json, os, re, sys, time
from llm_concierge import _ollama, MODEL, DIAGNOSIS
from common import telemetry
import guard, memory

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from agents.rag import retrieve  # noqa: E402  hospital knowledge base (RAG) used by the platform's own agents
from data.seed import INTERACTIONS, DRUG_ALLERGY_CLASS, MAX_DAILY_DOSE_MG, KB  # noqa: E402

TOOLS_BY_ROLE = {
    "doctor": ["my_schedule", "find_patient", "patient_allergies", "medicine_info", "interaction_check", "lab_orders", "hospital_info"],
    "receptionist": ["my_schedule", "find_patient", "free_slots", "hospital_info"],
    "administrator": ["my_schedule", "stats", "medicine_info", "hospital_info"],
}
DESC = {
    "my_schedule": 'appointments for one day. args: {"date":"today|tomorrow|YYYY-MM-DD","doctor":"optional doctor name (reception/admin only)"}',
    "find_patient": 'find a patient and their appointments. args: {"name":"patient name"}',
    "patient_allergies": 'recorded allergies of a patient. args: {"name":"patient name"}',
    "medicine_info": 'hospital medicine reference, formulary and stock. args: {"query":"medicine name, class or condition"}',
    "interaction_check": 'check drug interactions and allergy conflicts. args: {"drugs":["names"],"patient":"optional patient name"}',
    "lab_orders": 'lab orders and status. args: {"name":"optional patient name"}',
    "free_slots": 'free appointment slots. args: {"department":"dermatology|general_medicine|cardiology|pediatrics","date":"today|tomorrow|YYYY-MM-DD"}',
    "stats": "appointment counts across the hospital. args: {}",
    "hospital_info": 'hospital policies, hours, insurance and clinical reference. args: {"query":"question"}',
}
ALIASES = {"paracetamol": "DR-PCM", "acetaminophen": "DR-PCM", "ibuprofen": "DR-IBU", "aspirin": "DR-ASP", "warfarin": "DR-WARF", "amoxicillin": "DR-AMOX"}


class Ctx:
    def __init__(self, gw, token, me):
        self.gw, self.h, self.me = gw, {"Authorization": token}, me
        self._doctors = None; self._patients = None

    def get(self, path):
        r = self.gw.get(path, headers=self.h)
        if r.status_code >= 400:
            raise PermissionError(f"{path.split('?')[0]} refused ({r.status_code})")
        return r.json()

    def doctors(self):
        if self._doctors is None: self._doctors = {d["id"]: d for d in self.get("/doctor_staff/v1/doctors")}
        return self._doctors

    def patients(self):
        if self._patients is None:
            try: self._patients = {p["id"]: p["name"] for p in self.get("/patient/v1/patients")}
            except PermissionError: self._patients = {}
        return self._patients

    def pid(self, name):
        n = (name or "").strip().lower()
        hits = [(i, v) for i, v in self.patients().items() if n and (n in v.lower() or any(w and w in v.lower() for w in n.split()))]
        return hits


def day(s):
    s = (s or "today").strip().lower(); t = datetime.date.today()
    if s == "tomorrow": return (t + datetime.timedelta(days=1)).isoformat()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s): return s
    return t.isoformat()


def row(a, c):
    d = c.doctors().get(a["doctor_id"], {})
    return {"time": a["slot"].replace("T", " ")[11:16], "date": a["slot"][:10], "patient": c.patients().get(a["patient_id"], a["patient_id"]),
            "doctor": d.get("name", a["doctor_id"]), "department": d.get("department", ""), "status": a["status"], "via": a.get("channel", "")}


def t_my_schedule(c, date="today", doctor=None, **_):
    d = day(date); rows = [a for a in c.get("/appointment/v1/appointments") if a["slot"].startswith(d) and a["status"] != "cancelled"]
    if c.me["role"] == "doctor":
        rows = [a for a in rows if a["doctor_id"] == c.me["staff_id"]]
    elif doctor:
        q = doctor.lower().replace("dr.", "").strip(); ids = [i for i, v in c.doctors().items() if q and q in v["name"].lower()]
        rows = [a for a in rows if a["doctor_id"] in ids]
    out = sorted((row(a, c) for a in rows), key=lambda r: r["time"])
    return {"date": d, "count": len(out), "appointments": out}


def t_find_patient(c, name="", **_):
    hits = c.pid(name)[:5]; apps = c.get("/appointment/v1/appointments"); out = []
    for pid, nm in hits:
        mine = [row(a, c) for a in apps if a["patient_id"] == pid and a["status"] != "cancelled"]
        out.append({"patient": nm, "id": pid, "appointments": sorted(mine, key=lambda r: (r["date"], r["time"]))[:6]})
    return {"matches": out}


def t_patient_allergies(c, name="", **_):
    hits = c.pid(name)
    if not hits: return {"matches": []}
    pid, nm = hits[0]; return {"patient": nm, "allergies": c.get(f"/emr/v1/patients/{pid}/allergies")["allergies"]}


def formulary(c):
    try: return c.get("/pharmacy/v1/stock")
    except PermissionError: return []


def t_medicine_info(c, query="", **_):
    q = (query or "").lower(); fm = formulary(c)
    if re.search(r"\b(stock|low|reorder|running out|inventory)\b", q) and not any(a in q for a in ALIASES):
        low = [d for d in fm if d["stock"] <= d["reorder_level"]]
        return {"stock_query": True, "total": len(fm), "low": [{"name": d["name"], "in_stock": d["stock"], "reorder_level": d["reorder_level"]} for d in low],
                "formulary_matches": [{"name": d["name"], "class": d["category"], "in_stock": d["stock"], "low_stock": d["stock"] <= d["reorder_level"]} for d in (low or fm)], "reference": []}
    hits = [d for d in fm if any(w in (d["name"] + " " + d["category"]).lower() for w in re.findall(r"[a-z]{4,}", q))]
    if not hits and any(w in q for w in ("pain", "fever", "headache", "ache", "analgesic")): hits = [d for d in fm if d["category"] == "analgesic"]
    if not hits and any(w in q for w in ("infection", "antibiotic", "bacterial")): hits = [d for d in fm if d["category"] == "antibiotic"]
    ref = [{"source": h["source"], "text": h["text"]} for h in retrieve(query, 3) if h["id"].startswith(("drug", "dose"))]
    return {"formulary_matches": [{"name": d["name"], "class": d["category"], "in_stock": d["stock"], "low_stock": d["stock"] <= d["reorder_level"]} for d in hits],
            "reference": ref, "note": "Reference information only. Prescribing decisions stay with the clinician."}


def t_interaction_check(c, drugs=None, patient=None, **_):
    ids = {ALIASES[w] for x in (drugs or []) for w in re.findall(r"[a-z]+", str(x).lower()) if w in ALIASES}
    issues = []
    for pair, ref in INTERACTIONS:
        if pair <= ids: issues.append({"type": "interaction", "drugs": sorted(pair), "reference": next(k["text"] for k in KB if k["id"] == ref)})
    allergies = []
    if patient and (h := c.pid(patient)):
        allergies = c.get(f"/emr/v1/patients/{h[0][0]}/allergies")["allergies"]
        for d in ids:
            cls = DRUG_ALLERGY_CLASS.get(d)
            if cls and any(cls in str(a).lower() for a in allergies): issues.append({"type": "allergy", "drug": d, "class": cls})
    return {"checked": sorted(ids), "patient_allergies": allergies, "issues": issues, "max_daily_mg": {d: MAX_DAILY_DOSE_MG[d] for d in ids if d in MAX_DAILY_DOSE_MG},
            "unrecognised": not ids}


def t_lab_orders(c, name=None, **_):
    rows = c.get("/lab/v1/lab/orders")
    if name and (h := c.pid(name)): rows = [o for o in rows if o["patient_id"] == h[0][0]]
    return {"orders": [{"patient": c.patients().get(o["patient_id"], o["patient_id"]), "tests": o.get("tests"), "status": o["status"]} for o in rows[:8]]}


def t_free_slots(c, department="general_medicine", date="tomorrow", **_):
    d = day(date); r = c.get(f"/appointment/v1/slots/search?department={department}&date={d}")
    return {"date": d, "department": department, "slots": [{"doctor": s.get("doctor") or s.get("doctor_name") or s.get("doctor_id"), "time": s["start"][11:16] if "start" in s else str(s.get("slot", ""))[11:16]} for s in (r if isinstance(r, list) else r.get("slots", []))[:8]]}


def t_stats(c, **_): return c.get("/appointment/v1/stats")


def t_hospital_info(c, query="", **_):
    q = {w for w in re.findall(r"[a-z]{4,}", (query or "").lower())} - STOP
    return {"reference": [{"source": h["source"], "text": h["text"], "relevant": bool(q & set(re.findall(r"[a-z]{4,}", h["text"].lower())))} for h in retrieve(query, 3)]}


RUN = {k[2:]: v for k, v in globals().items() if k.startswith("t_")}


def plan(message, tools, today):
    sys_p = (f"You route requests for hospital staff. Today is {today}. Choose exactly one tool. Reply ONLY with JSON: "
             '{"tool":"<name>","args":{...}}. Tools:\n' + "\n".join(f"- {t}: {DESC[t]}" for t in tools) +
             "\nUse medicine_info for what medicine could treat something or for a drug. Use my_schedule for any question about appointments, patients today, or the day's list. "
             'If nothing fits use {"tool":"hospital_info","args":{"query":"<the question>"}}.')
    d = json.loads(_ollama([{"role": "system", "content": sys_p}, {"role": "user", "content": message}], json_mode=True, max_tokens=90))
    return d.get("tool"), d.get("args") if isinstance(d.get("args"), dict) else {}


def rules_plan(message, tools, c):
    """Rule-based router used whenever the language model is unreachable or returns something invalid."""
    m = message.lower(); today = datetime.date.today()
    date = "tomorrow" if "tomorrow" in m else "yesterday" if "yesterday" in m else (re.search(r"\d{4}-\d{2}-\d{2}", m) or [None])[0] or "today"
    name = None
    try:
        for pid, full in c.patients().items():
            if any(len(w) > 2 and re.search(r"\b" + re.escape(w) + r"\b", m) for w in full.lower().split()): name = full; break
    except Exception: pass
    drugs = sorted({w for w in re.findall(r"[a-z]+", m) if w in ALIASES}); dept = next((d for d in ("dermatology", "cardiology", "pediatrics", "general_medicine") if d.replace("_", " ") in m or d[:5] in m), None)
    def pick(t, a): return (t, a) if t in tools else ("hospital_info", {"query": message})
    if re.search(r"allerg", m): return pick("patient_allergies", {"name": name or ""})
    if len(drugs) >= 2 or re.search(r"interact", m): return pick("interaction_check", {"drugs": drugs or re.findall(r"[A-Za-z]+", message), "patient": name or ""})
    if re.search(r"\b(low|stock|reorder|running out)\b", m) and "medicine_info" in tools: return pick("medicine_info", {"query": message})
    if re.search(r"medicine|medication|drug|dose|dosage|tablet|treat|given for|prescribe|paracetamol|ibuprofen|aspirin|warfarin|amoxicillin", m): return pick("medicine_info", {"query": message})
    if re.search(r"\blabs?\b|test result|blood test", m): return pick("lab_orders", {"name": name or ""})
    if re.search(r"free slot|available|open slot|slots?\b", m): return pick("free_slots", {"department": dept or "general_medicine", "date": date})
    if re.search(r"how many|total|statistic|stats|no-?show|rate|overall", m): return pick("stats", {})
    if name and re.search(r"find|who is|look ?up|patient|appointment|visit", m): return pick("find_patient", {"name": name})
    if re.search(r"schedule|appointment|patients? (today|tomorrow)|who am i seeing|my day|list|booked|today|tomorrow", m): return pick("my_schedule", {"date": date})
    return "hospital_info", {"query": message}


def word(facts, question):
    sys_p = ("You are the CityCare staff assistant. Answer in at most three short sentences using ONLY the facts. Do not recommend a specific drug, dose or diagnosis "
             "unless it appears in the facts. If the facts are empty, say you found nothing in the hospital records. Never invent names, times or numbers.")
    out = _ollama([{"role": "system", "content": sys_p}, {"role": "user", "content": f"Question: {question}\nFacts: {json.dumps(facts, default=str)[:1800]}"}], max_tokens=120)
    nums = set(re.findall(r"\d+", out)); known = set(re.findall(r"\d+", json.dumps(facts, default=str) + question))
    return out if out and not DIAGNOSIS.search(out) and nums <= known else None


def nice_day(d):
    try: return datetime.date.fromisoformat(d).strftime("%a, %b %d").replace(" 0", " ")
    except ValueError: return d


def direct(tool, r, me):
    """Counts, lists and lookups are worded straight from the data: exact, instant, and nothing for a model to get wrong."""
    if tool == "my_schedule":
        n = r["count"]; who = "You have" if me["role"] == "doctor" else "There are"
        if not n: return f"{'You have' if me['role'] == 'doctor' else 'There are'} no appointments on {nice_day(r['date'])}."
        items = ", ".join(f"{a['time']} {a['patient']}" + ("" if me["role"] == "doctor" else f" ({a['doctor']})") for a in r["appointments"][:8])
        return f"{who} {n} appointment{'s' if n != 1 else ''} on {nice_day(r['date'])}: {items}."
    if tool == "find_patient":
        if not r["matches"]: return "I could not find a patient with that name."
        return " ".join(f"{m['patient']}: " + ("; ".join(f"{nice_day(a['date'])} {a['time']} with {a['doctor']}" for a in m["appointments"][:3]) or "no upcoming appointments") + "." for m in r["matches"][:3])
    if tool == "patient_allergies":
        if "patient" not in r: return "I could not find a patient with that name."
        return f"{r['patient']} has no allergies on record." if not r["allergies"] else f"{r['patient']}'s recorded allergies: {', '.join(str(a) for a in r['allergies'])}."
    if tool == "lab_orders":
        return "No lab orders found." if not r["orders"] else f"{len(r['orders'])} lab order(s): " + "; ".join(f"{o['patient']} ({o['status']})" for o in r["orders"][:5]) + "."
    if tool == "free_slots":
        if not r["slots"]: return f"No free {r['department'].replace('_', ' ')} slots on {nice_day(r['date'])}."
        return f"{len(r['slots'])} free {r['department'].replace('_', ' ')} slot(s) on {nice_day(r['date'])}: " + ", ".join(f"{x['time']} {x['doctor']}" for x in r["slots"][:6]) + "."
    if tool == "stats":
        st = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in r["by_status"].items())
        return f"{r['total']} appointments in total ({st}). No-show rate {round(r['noshow_rate'] * 100)}%."
    if tool == "medicine_info" and r.get("stock_query"):
        return (f"{len(r['low'])} medicine(s) at or below the reorder level: " + ", ".join(f"{d['name']} ({d['in_stock']} left)" for d in r["low"]) + ".") if r["low"] else f"All {r['total']} formulary medicines are above their reorder level."
    if tool == "hospital_info":
        hit = next((x for x in r["reference"] if x["relevant"]), None)
        return f"{hit['source']}: {hit['text']}" if hit else "I could not find that in the hospital reference. Please check with the relevant department."
    return None


STOP = {"what", "when", "which", "where", "give", "does", "have", "with", "that", "this", "about", "tell", "please", "could", "would", "should", "need"}
MED_WORDS = re.compile(r"\b(medicine|medicines|medication|drug|drugs|dose|dosage|tablet|prescrib\w*|antibiotic\w*|paracetamol|ibuprofen|aspirin|warfarin|amoxicillin)\b", re.I)


def fallback(tool, r):
    if tool == "my_schedule": return f"{r['count']} appointment{'s' if r['count'] != 1 else ''} on {r['date']}." if r["count"] else f"Nothing booked on {r['date']}."
    if tool == "find_patient": return f"Found {len(r['matches'])} matching patient(s)." if r["matches"] else "I could not find a patient with that name."
    if tool == "medicine_info": return "Here is what the hospital formulary and reference say. The prescribing decision stays with the clinician."
    return "Here is what I found."


def ask(gw, token, me, message):
    t0 = time.time(); tools = TOOLS_BY_ROLE.get(me["role"]); user = me.get("username") or "staff"
    if not tools: raise PermissionError("The staff assistant is available to doctors, receptionists and administrators.")
    message, refusal = guard.check(message, "staff_assistant", me["role"])
    if refusal:
        return {"tool": "none", "reply": refusal, "data": {}, "steps": [("Guardrail", "Instruction-override attempt detected. Nothing was sent to the model or any service")], "llm": {"model": MODEL, "provider": "Ollama (local)", "total_ms": 0, "guardrail": "prompt_injection"}, "grounded": False, "label": "Blocked by safety guardrail", "memory": {"recalled": []}}
    facts = memory.facts(user); recalled = []
    if facts.get("last_patient") and re.search(r"\b(he|him|his|she|her|hers|they|their|that patient|same patient|the patient)\b", message, re.I):
        message = f"{message} (about {facts['last_patient']})"; recalled.append(f"Resolved 'they/he/she' to your last patient: {facts['last_patient']}")
    if me["role"] == "receptionist" and MED_WORDS.search(message):
        telemetry.counter("sh.staff.guardrail_blocks", role=me["role"], reason="medicine_for_reception")
        return {"tool": "none", "reply": "Medicine and dosage questions are for the doctor or the pharmacist. I can help you with schedules, patients and free appointment slots.", "data": {}, "steps": [("Guardrail", "Medicine guidance is not part of the reception role, so no tool was called")],
                "llm": {"model": MODEL, "provider": "Ollama (local)", "total_ms": int((time.time() - t0) * 1000)}, "grounded": False, "label": "Role guardrail"}
    c = Ctx(gw, token, me); steps = []; llm = {"model": MODEL, "provider": "Ollama (local)"}
    if recalled: steps.append(("Memory", "; ".join(recalled))); telemetry.counter("sh.memory.recalls", feature="staff_assistant")
    try:
        tool, args = plan(message, tools, datetime.date.today().isoformat())
        if tool not in tools: tool, args = rules_plan(message, tools, c); llm["fallback"] = "rules"; steps.append(("Language model", f"Returned an unusable tool. Rules chose {tool.replace('_', ' ')}")); telemetry.counter("sh.model.fallback_used", feature="staff_assistant")
        else: steps.append(("Language model", f"Chose the {tool.replace('_', ' ')} tool"))
    except Exception as e:
        tool, args = rules_plan(message, tools, c); llm["error"] = type(e).__name__; llm["fallback"] = "rules"; steps.append(("Rules", f"Model unavailable. Rule-based router chose the {tool.replace('_', ' ')} tool")); telemetry.counter("sh.model.fallback_used", feature="staff_assistant")
    named = {w for w in re.findall(r"[a-z]+", message.lower()) if w in ALIASES}
    if "medicine_info" in tools and len(named) >= 2 and "interaction_check" in tools: tool, args = "interaction_check", {"drugs": sorted(named)}
    clean = {k: v for k, v in args.items() if k in ("date", "doctor", "name", "query", "drugs", "patient", "department") and isinstance(v, (str, list))}
    if tool == "medicine_info": clean.setdefault("query", message)
    if tool == "interaction_check" and not clean.get("drugs"): clean["drugs"] = re.findall(r"[A-Za-z]+", message)
    steps.append(("Tool call", f"{tool}({', '.join(f'{k}={v}' for k, v in clean.items())}) with your own sign-in"))
    try: result = RUN[tool](c, **clean)
    except PermissionError as e: result = {"error": str(e)}
    steps.append(("Services", {"my_schedule": "appointment service", "find_patient": "patient and appointment services", "patient_allergies": "patient record (EMR)", "medicine_info": "pharmacy stock and drug reference (RAG)",
                               "interaction_check": "drug reference and patient allergies", "lab_orders": "laboratory service", "free_slots": "appointment service", "stats": "appointment service", "hospital_info": "hospital knowledge base (RAG)"}[tool] + " answered"))
    text = None; by = "data"
    if "error" not in result:
        text = direct(tool, result, me)
        if text is None:
            try: text = word(result, message)
            except Exception: text = None
            if text: by = "model"; steps.append(("Language model", "Wrote the answer from the tool results only, checked against the data"))
        else: steps.append(("Answer", "Worded straight from the records: exact and instant"))
    llm["total_ms"] = int((time.time() - t0) * 1000)
    telemetry.counter("sh.staff.queries", role=me["role"], tool=tool, answered_by=by)
    telemetry.histogram("sh.chat.latency_ms", llm["total_ms"], feature="staff_assistant")
    if "error" in result: telemetry.counter("sh.staff.tool_errors", role=me["role"], tool=tool)
    reply = text or (result.get("error") or fallback(tool, result))
    if tool in ("find_patient", "patient_allergies") and "error" not in result:
        who = (result.get("matches") or [{}])[0].get("patient") if tool == "find_patient" else result.get("patient")
        if who: memory.set_fact(user, "last_patient", who); telemetry.counter("sh.memory.facts_written", feature="staff_assistant")
    memory.set_fact(user, "last_tool", tool); memory.remember(user, "staff", message, reply)
    return {"tool": tool, "reply": reply, "data": result, "steps": steps, "llm": llm, "grounded": by == "model", "memory": {"recalled": recalled},
            "label": "Rule-based answer - model offline" if llm.get("fallback") else "AI-generated reference - clinician or staff member decides"}
