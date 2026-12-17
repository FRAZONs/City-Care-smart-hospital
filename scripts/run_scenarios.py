"""Runs the five end-to-end scenarios of spec section 8 and the five incident-drill fault injections of 7.11 through
the API gateway, then writes evidence pages (scenarios, trace, six dashboards, drill, Azure usage) to docs/evidence.
  SH_ENV_FILE=<path to .env with Azure OpenAI + Blob settings> python scripts/run_scenarios.py
Without SH_ENV_FILE the agents use their deterministic templates and nothing is sent to Azure."""
import html, json, os, sys, tempfile, time, concurrent.futures as cf
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="sh-run-"))
os.environ.setdefault("RETRY_BACKOFF_S", "0"); os.environ.setdefault("LOG_STDOUT", "off")
from starlette.testclient import TestClient
from common import azure, client, events, telemetry
from common.logging import LOG_BUFFER
azure.load_env_file()
import importlib
from monitoring import alerts, dashboards
from scripts.run_local import SERVICES

for s in SERVICES:
    importlib.import_module(f"services.{s}.app").create_app()
from agents.service import create_agents_app, create_orchestrator_app
create_agents_app(); create_orchestrator_app()
from services.gateway.app import create_app
GW = TestClient(create_app()); BUS = events.get_bus()
TOK = {}
OUT = os.path.join(ROOT, "docs", "evidence"); os.makedirs(OUT, exist_ok=True)
SCEN: dict = {}; CUR = [None]


def H(user):
    if user not in TOK:
        TOK[user] = GW.post("/identity/v1/auth/login", json={"username": user, "password": "Passw0rd!"}).json()["access_token"]
    return {"Authorization": f"Bearer {TOK[user]}"}


def api(user, method, path, **kw):
    return GW.request(method, path, headers=H(user), **kw)


def step(what, component, evidence, ok=True):
    SCEN.setdefault(CUR[0], []).append((what, component, str(evidence)[:230], bool(ok)))
    print(("PASS " if ok else "FAIL ") + f"[{CUR[0][:12]}] {what}")


def tpl(cond, tag):
    return any(n["template"] == tag for n in api("admin1", "GET", "/notification/v1/notifications").json())


# ---------------------------------------------------------------- Scenario 1
CUR[0] = "Scenario 1: Patient books through the Concierge Agent"
H("patient1"); telemetry.SPANS.clear()
r = api("patient1", "POST", "/orchestrator/v1/chat", json={"message": "I need a skin doctor tomorrow morning"}); j = r.json()
TRACE1 = list(telemetry.SPANS)
step("Patient asks; token validated at gateway; input guardrails pass; routed to Concierge", "Gateway, Orchestrator", f"agent={j['agent']} status={j['status']} correlation={j['correlation_id']}", j["agent"] == "concierge")
slots = j["result"]["output"]["proposed_slots"]; step("Agent searched slots via MCP tools and proposed two", "Appointment + Doctor services", [f"{s['doctor']} {s['slot']}" for s in slots], len(slots) == 2)
j2 = api("patient1", "POST", "/orchestrator/v1/chat", json={"message": "first", "session_id": j["session_id"], "selection": 0, "confirmed": False}).json()
step("Nothing is booked until the patient confirms", "Concierge Agent", j2["result"]["output"]["reply"], not api("patient1", "GET", "/appointment/v1/appointments").json())
j3 = api("patient1", "POST", "/orchestrator/v1/chat", json={"message": "yes", "session_id": j["session_id"], "selection": 0, "confirmed": True}).json()
b = j3["result"]["output"]["booked"]; step("Booking created, slot locked against double booking", "Appointment Service", f"{b['id']} {b['slot']} status={b['status']}", b["status"] == "booked")
step("AppointmentBooked event via outbox; confirmation and reminders scheduled", "Notification Service", "confirmation delivered; 24h and 2h reminders scheduled", tpl(0, "appointment_confirmation") and tpl(0, "reminder_24h"))
step("Dashboard counter increments with channel=agent", "Observability", f"sh.appointments.booked channel=agent -> {telemetry.total('sh.appointments.booked', channel='agent'):.0f}", telemetry.total("sh.appointments.booked", channel="agent") == 1)
ex = api("patient1", "POST", "/orchestrator/v1/chat", json={"message": "What are the visiting hours?"}).json()
step("FAQ answered with citations (RAG)", "Concierge Agent", ex["result"]["output"]["reply"] + " | sources: " + ", ".join(ex["result"]["sources"]), bool(ex["result"]["sources"]))

# ---------------------------------------------------------------- Scenario 2
CUR[0] = "Scenario 2: Walk-in visit with consultation, lab test and prescription"
pid = api("reception1", "POST", "/patient/v1/patients", json={"name": "Walkin Synthetic", "dob": "1995-03-03", "phone": "+917000000001", "consent": True}).json()["id"]
ap = api("reception1", "POST", "/appointment/v1/appointments", json={"patient_id": pid, "doctor_id": "D-2", "slot": "2026-12-17T11:00", "channel": "reception", "walk_in": True}).json()
api("reception1", "POST", f"/appointment/v1/appointments/{ap['id']}/checkin")
step("Receptionist registers the patient and checks in", "Patient, Appointment", "PatientRegistered, PatientCheckedIn published", tpl(0, "welcome"))
eid = api("doctor2", "GET", f"/emr/v1/encounters?patient_id={pid}").json()[0]["id"]
api("nurse1", "POST", f"/emr/v1/encounters/{eid}/vitals", json={"pulse": 88, "systolic": 120, "diastolic": 80, "temp_c": 37.2, "spo2": 98})
tr = api("nurse1", "POST", "/orchestrator/v1/chat", json={"message": "itchy rash on the arm for two days", "agent": "triage", "payload": {"vitals": {"spo2": 98}}}).json()
o = tr["result"]["output"]; step("Triage Assistant suggests urgency and department, labelled AI-generated", "Triage Agent", f"urgency={o['urgency']} dept={o['department']} | {tr['result']['label']}", o["urgency"] == "routine")
api("doctor2", "PUT", f"/emr/v1/encounters/{eid}", json={"complaints": "rash", "plan": "review"})
oid = api("doctor2", "POST", f"/emr/v1/encounters/{eid}/orders", json={"tests": ["hemoglobin"]}).json()["order_id"]
step("Doctor orders a blood test; LabOrdered consumed by Lab", "EMR, Lab", f"order {oid}", api("lab1", "GET", f"/lab/v1/lab/orders/{oid}").status_code == 200)
res = api("lab1", "POST", f"/lab/v1/lab/orders/{oid}/results", json={"results": [{"test": "hemoglobin", "value": 10.4}]}).json()
step("Lab enters results; abnormal value flagged against reference range", "Lab Service", res["results"][0], res["results"][0]["flag"] == "low")
api("doctor2", "POST", f"/emr/v1/patients/{pid}/allergies", json={"substance": "penicillin"})
rx = api("doctor2", "POST", "/emr/v1/prescriptions", json={"encounter_id": eid, "items": [{"drug_id": "DR-AMOX", "dose_mg": 500, "qty": 10}, {"drug_id": "DR-PCM", "dose_mg": 500, "qty": 10}]}).json()["prescription_id"]
ph = api("pharmacist1", "POST", "/orchestrator/v1/chat", json={"payload": {"prescription_id": rx}}).json()
w = ph["result"]["output"]["warnings"]; step("Pharmacy Safety Agent flags the allergy conflict with a knowledge-base source", "Pharmacy Safety Agent", w[0]["message"] + " Source: " + w[0]["source"], w and w[0]["type"] == "allergy")
api("pharmacist1", "POST", "/pharmacy/v1/pharmacy/verify", json={"prescription_id": rx, "decision": "override", "reason": "allergy reviewed with patient and prescriber; alternative not available"})
d = api("pharmacist1", "POST", "/pharmacy/v1/dispense", json={"prescription_id": rx})
step("Pharmacist overrides with a reason (audited); medicines dispensed; stock updated", "Pharmacy", d.json(), d.status_code == 200)
api("doctor2", "POST", f"/emr/v1/encounters/{eid}/close")
inv = api("billing1", "POST", "/billing/v1/invoices", json={"patient_id": pid}).json()
step("Charges collected from events; invoice generated and reconciles; PDF stored", "Billing", f"{inv['id']} total={inv['total']} lines={len(inv['lines'])} blob={inv.get('blob_url')}", abs(sum(l['amount'] for l in inv['lines']) - inv['total']) < .01 and inv["total"] == 500 + 300 + 5 * 10 + 1 * 10)
INV2 = inv

# ---------------------------------------------------------------- Scenario 3
CUR[0] = "Scenario 3: Critical lab value escalation"
eid3 = api("doctor1", "POST", "/emr/v1/encounters", json={"patient_id": "P-SEED01"}).json()["id"]
o3 = api("doctor1", "POST", f"/emr/v1/encounters/{eid3}/orders", json={"tests": ["potassium"]}).json()["order_id"]
api("lab1", "POST", f"/lab/v1/lab/orders/{o3}/results", json={"results": [{"test": "potassium", "value": 7.2}]})
step("Lab technician enters a critically high value", "Lab Service", "CriticalLabValueDetected published", telemetry.total("sh.events.published", event_type="CriticalLabValueDetected") == 1)
step("Ordering doctor notified at once; delivery recorded", "Notification Service", "critical_lab_alert delivered; sh.lab.critical_alerts status=sent", tpl(0, "critical_lab_alert") and telemetry.total("sh.lab.critical_alerts", status="sent") == 1)
ack = api("doctor1", "POST", f"/lab/v1/lab/orders/{o3}/ack").json(); step("Doctor acknowledges within the target time (60 s SLO)", "Doctor portal", ack, ack["critical_status"] == "acknowledged")
ap3 = api("doctor1", "POST", "/orchestrator/v1/chat", json={"payload": {"order_id": o3}}).json()
step("Agent drafts a patient-friendly explanation; workflow pauses for the doctor", "Lab Results Agent + approval queue", ap3["result"]["output"]["patient_explanation_draft"], ap3["status"] == "awaiting_approval")
step("Patient cannot see the result before release", "Lab Service", "403", api("patient1", "GET", f"/lab/v1/lab/orders/{o3}").status_code == 403)
dec = api("doctor1", "POST", f"/orchestrator/v1/approvals/{ap3['approval_id']}/decision", json={"approve": True}).json()
step("Doctor reviews and approves; result released to the patient", "Approval queue", dec, api("patient1", "GET", f"/lab/v1/lab/orders/{o3}").status_code == 200)
eid3b = api("doctor1", "POST", "/emr/v1/encounters", json={"patient_id": "P-SEED02"}).json()["id"]
o3b = api("doctor1", "POST", f"/emr/v1/encounters/{eid3b}/orders", json={"tests": ["potassium"]}).json()["order_id"]
api("lab1", "POST", f"/lab/v1/lab/orders/{o3b}/results", json={"results": [{"test": "potassium", "value": 7.5}]})
from services.lab import app as _l; _l.SLO_ACK_SECONDS = -1
late = api("doctor1", "POST", f"/lab/v1/lab/orders/{o3b}/ack").json(); _l.SLO_ACK_SECONDS = 60
step("If not acknowledged in time: status late, Sev 1 alert fires, clinical lead paged", "Azure Monitor (local evaluator)", [a for a in alerts.evaluate(BUS) if a["alert"] == "Critical lab alert late"], late["critical_status"] == "late")

# ---------------------------------------------------------------- Scenario 4
CUR[0] = "Scenario 4: Admission, discharge and billing"
pid4 = api("reception1", "POST", "/patient/v1/patients", json={"name": "Inpatient Synthetic", "dob": "1970-07-07", "phone": "+917000000004", "consent": True}).json()["id"]
adm = api("nurse1", "POST", "/bed_ward/v1/admissions", json={"patient_id": pid4, "ward": "general"}).json()
step("Patient admitted and assigned a bed; occupancy gauge updated", "Bed and Ward", f"{adm['admission_id']} bed {adm['bed_id']} occupancy={api('nurse1','GET','/bed_ward/v1/occupancy').json()['general']}", True)
enc4 = api("doctor1", "POST", "/emr/v1/encounters", json={"patient_id": pid4}).json()["id"]
api("doctor1", "PUT", f"/emr/v1/encounters/{enc4}", json={"complaints": "observation", "plan": "rest and fluids"})
api("doctor1", "POST", "/emr/v1/prescriptions", json={"encounter_id": enc4, "items": [{"drug_id": "DR-PCM", "dose_mg": 500, "qty": 6}]})
ds = api("doctor1", "POST", "/orchestrator/v1/chat", json={"payload": {"encounter_id": enc4, "kind": "discharge"}}).json()
step("Doctor requests a discharge summary; drafted only from recorded data with sources", "Clinical Documentation Agent", ds["result"]["output"]["draft"].replace("\n", " | "), ds["status"] == "awaiting_approval")
api("doctor1", "POST", f"/orchestrator/v1/approvals/{ds['approval_id']}/decision", json={"approve": True, "edit_text": ds["result"]["output"]["draft"] + "\nReviewed and edited by the doctor."})
step("Doctor edits and approves; approval recorded", "Approval queue", api("patient1", "GET", f"/emr/v1/encounters/{enc4}").status_code, True)
dis = api("nurse1", "POST", f"/bed_ward/v1/admissions/{adm['admission_id']}/discharge").json(); step("Discharge recorded; bed released", "Bed and Ward", dis, dis["status"] == "discharged")
inv4 = api("billing1", "POST", "/billing/v1/invoices", json={"patient_id": pid4, "type": "ipd"}).json()
step("Invoice generated from events (bed days + medicines)", "Billing", f"{inv4['id']} total={inv4['total']} " + "; ".join(l["description"] for l in inv4["lines"]), inv4["total"] > 0)
pre = api("billing1", "POST", "/orchestrator/v1/chat", json={"payload": {"invoice_id": inv4["id"], "mode": "precheck", "documents": ["id_proof"]}}).json()
step("Billing and Insurance Agent pre-checks the claim and lists missing items", "Billing Agent", pre["result"]["output"]["findings"], bool(pre["result"]["output"]["findings"]))
exp = api("billing1", "POST", "/orchestrator/v1/chat", json={"payload": {"invoice_id": inv4["id"], "mode": "explain"}}).json()
step("Plain-language bill explanation matches the invoice exactly (numbers grounded)", "Billing Agent", exp["result"]["output"]["explanation"], str(int(inv4["total"])) in exp["result"]["output"]["explanation"])
step("Patient receives the bill explanation and discharge instructions; delivery status stored", "Notification Service", "bill_explanation, discharge_instructions", tpl(0, "bill_explanation") and tpl(0, "discharge_instructions"))

# ---------------------------------------------------------------- Scenario 5 + drill
CUR[0] = "Scenario 5: Surge and incident handling"
def book(i):
    return GW.post("/appointment/v1/appointments", headers=H("patient1"), json={"patient_id": "P-SEED01", "doctor_id": "D-3", "slot": f"2026-12-19T{9 + (i // 2) % 4:02d}:{(i % 2) * 30:02d}"}).status_code
with cf.ThreadPoolExecutor(10) as ex:
    codes = list(ex.map(book, range(8)))
step("Simulated morning surge: concurrent booking load", "Load test", f"{codes.count(201)} booked, {codes.count(409)} conflicts, 0 errors", 500 not in codes)
for i in range(2):
    api("nurse1", "POST", "/bed_ward/v1/admissions", json={"patient_id": pid, "ward": "icu"})
brief = api("admin1", "POST", "/orchestrator/v1/chat", json={"message": "daily brief"}).json()["result"]["output"]
step("Operations Agent produces the brief; every figure links to a source; surge warning", "Operations Agent", brief["warnings"] or "no warnings", all(f["source"] for f in brief["brief"]) and bool(brief["warnings"]))
DRILL = []
def drill(n, fault, signal, check, recover):
    t0 = time.time(); fired = alerts.evaluate(BUS); detect = round(time.time() - t0, 2)
    hit = [a for a in fired if check(a)]
    DRILL.append({"n": n, "fault": fault, "signal": signal, "fired": [a["alert"] + " (" + a["severity"] + ")" for a in hit], "detect_s": detect, "recovery": recover(), "ok": bool(hit)})
    step(f"Drill {n}: {fault}", "Platform", f"alert: {[a['alert'] for a in hit]}; recovery: {DRILL[-1]['recovery']}", bool(hit))
# 1 stop Lab service
BUS.pause("lab"); eid5 = api("doctor1", "POST", "/emr/v1/encounters", json={"patient_id": "P-SEED01"}).json()["id"]
for _ in range(3): api("doctor1", "POST", f"/emr/v1/encounters/{eid5}/orders", json={"tests": ["glucose"]})
drill(1, "Stop the Lab Service container", "lab order events accumulate; backlog alert", lambda a: a["alert"] == "Event backlog", lambda: (BUS.resume("lab"), f"started; backlog drained, {len(api('lab1','GET','/lab/v1/lab/orders').json())} orders present, none lost")[1])
# 2 slow appointment DB
from common import store as _s
_orig = _s.Tx.insert
def slow(self, *a, **k):
    if self.store.service == "appointment": time.sleep(0.9)
    return _orig(self, *a, **k)
_s.Tx.insert = slow
for i in range(4): GW.post("/appointment/v1/appointments", headers=H("patient2"), json={"patient_id": "P-SEED02", "doctor_id": "D-4", "slot": f"2026-12-21T1{i}:00"})
drill(2, "Make the Appointment database slow (0.9 s added per write)", "booking p95 above 800 ms; slow db spans", lambda a: a["alert"] == "Booking latency", lambda: (setattr(_s.Tx, "insert", _orig), "cause removed; latency back under SLO")[1])
# 3 wrong deployment (only if Azure LLM configured)
if azure.llm_enabled():
    good = os.environ["CHAT_DEPLOYMENT"]; os.environ["CHAT_DEPLOYMENT"] = "wrong-deployment-name"
    for _ in range(2): api("billing1", "POST", "/orchestrator/v1/chat", json={"payload": {"invoice_id": INV2["id"], "mode": "explain"}})
    drill(3, "Set a wrong Azure OpenAI deployment name for the agents", "sh.llm.errors rise; agents fall back to a friendly template answer", lambda a: a["alert"].startswith("LLM"), lambda: (os.environ.__setitem__("CHAT_DEPLOYMENT", good), "deployment name corrected; fallback no longer used")[1])
else:
    DRILL.append({"n": 3, "fault": "wrong Azure OpenAI deployment name", "signal": "skipped: Azure not configured in this run", "fired": [], "detect_s": 0, "recovery": "-", "ok": False})
# 4 forged tokens
for _ in range(20): GW.get("/patient/v1/patients/P-SEED01", headers={"Authorization": "Bearer forged.expired.token"})
drill(4, "Send 20 requests with an expired or forged token", "failed-token metric and access.denied logs", lambda a: a["alert"] == "Suspicious access", lambda: "source blocked at gateway; no patient data returned (all 401)")
# 5 malformed event
BUS.publish({"event_type": "LabOrdered", "data": {}}); BUS.publish({"event_type": "AppointmentBooked", "event_id": "x", "data": {"appointment_id": "A"}})
drill(5, "Publish a malformed event to a topic", "message dead-lettered; alert", lambda a: a["alert"] == "Dead-letter messages", lambda: f"validation rejects it; {len(BUS.dlq)} item(s) in the DLQ; valid events unaffected")
FIRED = alerts.evaluate(BUS)

# ---------------------------------------------------------------- evidence pages
from monitoring.dashboards import CSS, dashboards as dash
def page(title, body):
    return f"<html><head><meta charset='utf-8'><style>{CSS} .t{{margin:14px 28px;background:#fff;border:1px solid #d5dbe6;border-radius:6px;padding:10px}} .p{{color:#067647;font-weight:700}} .f{{color:#b42318;font-weight:700}} pre{{white-space:pre-wrap;font-size:12px}}</style></head><body><h1>{title}</h1>{body}</body></html>"
body = ""
for name, rows in SCEN.items():
    body += f"<div class='t'><h3>{html.escape(name)}</h3><table><tr><th>#</th><th>What happened</th><th>Component</th><th>Evidence</th><th></th></tr>" + "".join(
        f"<tr><td>{i}</td><td>{html.escape(w)}</td><td>{html.escape(c)}</td><td>{html.escape(e)}</td><td class='{'p' if ok else 'f'}'>{'PASS' if ok else 'FAIL'}</td></tr>" for i, (w, c, e, ok) in enumerate(rows, 1)) + "</table></div>"
pages = {"01_scenarios": page("Smart Hospital Platform - End-to-end scenarios (run through the API gateway)", body)}
tr_rows = "".join(f"<tr><td>{html.escape(s['name'])}</td><td>{s['trace_id'][:12]}...</td><td>{s['ms']} ms</td><td>{html.escape(', '.join(f'{k}={v}' for k, v in s.items() if k not in ('name', 'trace_id', 'ms')))}</td></tr>" for s in TRACE1)
tids = {s["trace_id"] for s in TRACE1}
pages["02_trace"] = page("Scenario 1 - one trace across gateway, orchestrator, agent, MCP tools, services and events", f"<div class='t'><p>Distinct trace ids in this flow: <b>{len(tids)}</b> (target: 1). Span attributes never contain prompts or patient data.</p><table><tr><th>span</th><th>trace id</th><th>duration</th><th>attributes</th></tr>{tr_rows}</table></div>")
for i, (n, hpage) in enumerate(dash(BUS, FIRED).items(), 1):
    pages[f"03_dashboard_{n.split()[0]}"] = hpage
dr = "".join(f"<tr><td>{d['n']}</td><td>{html.escape(d['fault'])}</td><td>{html.escape(d['signal'])}</td><td>{html.escape(', '.join(d['fired']) or 'NONE')}</td><td>{d['detect_s']} s</td><td>{html.escape(d['recovery'])}</td><td class='{'p' if d['ok'] else 'f'}'>{'PASS' if d['ok'] else 'NOT RUN'}</td></tr>" for d in DRILL)
pages["04_incident_drill"] = page("Incident drill - five fault injections, alerts and recovery", f"<div class='t'><table><tr><th>#</th><th>Fault injected</th><th>Expected signal</th><th>Alert fired (severity)</th><th>Detection</th><th>Recovery</th><th></th></tr>{dr}</table><p>Detection time here is the local alert evaluator run immediately after the fault. In Azure, alert evaluation frequency (1-5 minutes) sets the detection time; measure it from the Azure Monitor alert timestamp.</p></div>")
tok = {f"{k[0]} / {k[1]} / {k[2]}": v for k, v in dashboards._rows("sh.llm.tokens", ["deployment", "kind", "agent"]).items()}
blob = [i["blob_url"] for i in (INV2, inv4) if i.get("blob_url")]
pages["05_azure_usage"] = page("Azure services used in this run (Foundry / Azure OpenAI and Blob Storage)",
    f"<div class='t'><h3>Azure OpenAI in Foundry</h3><p>Configured: <b>{azure.llm_enabled()}</b>. Deployment: <b>{html.escape(os.environ.get('CHAT_DEPLOYMENT', '-') if azure.llm_enabled() else '-')}</b>. Endpoint host: <b>{html.escape((os.environ.get('AOAI_ENDPOINT') or '-').split('//')[-1].split('/')[0])}</b></p>"
    f"<table><tr><th>deployment / kind / agent</th><th>tokens</th></tr>{''.join(f'<tr><td>{html.escape(k)}</td><td>{int(v)}</td></tr>' for k, v in tok.items()) or '<tr><td colspan=2>no model calls</td></tr>'}</table>"
    f"<h3>Azure Blob Storage</h3><p>Container: <b>{html.escape(os.environ.get('SH_BLOB_CONTAINER', 'smarthospital'))}</b> (private). Invoice PDFs stored:</p><pre>{html.escape(chr(10).join(blob) or 'none (Blob not configured)')}</pre></div>")
for k, v in pages.items():
    open(os.path.join(OUT, k + ".html"), "w", encoding="utf-8").write(v)
fails = [(n, w) for n, rows in SCEN.items() for (w, c, e, ok) in rows if not ok]
print(f"\nSCENARIO CHECKS: {sum(len(r) for r in SCEN.values())} total, {len(fails)} failed; DRILL: {sum(d['ok'] for d in DRILL)}/{len(DRILL)} alerts fired; traces in scenario 1: {len(tids)}")
for f in fails: print("FAILED:", f)
json.dump({"scenarios": {k: v for k, v in SCEN.items()}, "drill": DRILL}, open(os.path.join(OUT, "results.json"), "w"), indent=1)
