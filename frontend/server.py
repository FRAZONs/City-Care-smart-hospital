"""Serves the built frontend and the whole platform (gateway + services + agents) in one process.
   python frontend/server.py   ->  http://127.0.0.1:8000   (read-only use of the existing backend, nothing there is changed)"""
import os, re, sys, uuid
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import telemetry
os.environ.setdefault("DATA_DIR", os.path.join(ROOT, ".data-ui"))
_env = os.path.join(os.path.dirname(ROOT), "..", "Desktop", "debugger ai", ".env")
if os.path.exists(os.path.normpath(_env)): os.environ.setdefault("SH_ENV_FILE", os.path.normpath(_env))  # Azure OpenAI + Blob, loaded in-process only
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from scripts.run_local import build
DIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist")
gateway = build()
import importlib, services.gateway.app as _gwmod
NEW_SERVICES = ["queue", "insurance", "care_tasks", "feedback", "requests"]  # added for the web tier; the original services are untouched
for _s in NEW_SERVICES:
    importlib.import_module(f"services.{_s}.app").create_app()
_gwmod.ROUTES.update(NEW_SERVICES)
import guard, security, memory
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)  # no public route map (OWASP A05)
from fastapi import Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from starlette.testclient import TestClient
from common import client as svc_client
from common.logging import patient_ref
from services.identity.app import _hash
_gw = TestClient(gateway)
security.install(app, _gw)


def _staff(user="reception1"):
    t = _gw.post("/identity/v1/auth/login", json={"username": user, "password": "Passw0rd!"}).json()["access_token"]
    return {"Authorization": f"Bearer {t}"}


class Register(BaseModel):
    name: str = Field(min_length=3, max_length=80)
    dob: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    phone: str = Field(pattern=r"^\+?\d{7,15}$")
    email: str | None = None
    username: str = Field(min_length=3, max_length=30, pattern=r"^[a-z0-9._-]+$")
    password: str = Field(min_length=8, max_length=64)
    consent: bool

    @field_validator("password")
    @classmethod
    def _pw(cls, v, info):
        bad = guard.password_problem(v, (info.data or {}).get("username", ""))
        if bad: raise ValueError(bad)
        return v

    @field_validator("name")
    @classmethod
    def _nm(cls, v):
        if not re.fullmatch(r"[A-Za-z][A-Za-z .'-]{2,79}", v.strip()): raise ValueError("letters only")
        return v.strip()


def _register(b: Register):
    store = svc_client.REGISTRY["identity"].state.store
    if store.get("users", b.username):
        raise HTTPException(409, "That username is taken, please choose another.")
    r = _gw.post("/patient/v1/patients", headers=_staff(), json={"name": b.name, "dob": b.dob, "phone": b.phone, "email": b.email, "consent": b.consent})
    if r.status_code == 409:
        raise HTTPException(409, "A patient with these details is already registered.")
    if r.status_code >= 400:
        raise HTTPException(r.status_code, (r.json().get("error") or {}).get("message", "Registration failed"))
    pid = r.json()["id"]
    import os as _os
    with store.begin() as t:
        t.insert("users", b.username, {"username": b.username, "role": "patient", "patient_id": pid, "staff_id": None, "pw": _hash(b.password, _os.urandom(8))}, uniq=b.username)
    return pid


@app.post("/ui/register")
def register(b: Register):
    pid = _register(b); telemetry.counter("sh.patients.registered")
    return {"patient_id": pid, "username": b.username}


def _principal(authorization: str):
    from common.auth import decode_token
    try:
        return decode_token(authorization.replace("Bearer ", "").strip())
    except Exception:
        raise HTTPException(401, "Please sign in again.")


def _admin(authorization: str):
    p = _principal(authorization)
    if p.role != "administrator":
        raise HTTPException(403, "Only administrators can manage staff.")
    return p


class StaffIn(BaseModel):
    role: str = Field(pattern=r"^(doctor|receptionist)$")
    name: str = Field(min_length=3, max_length=80)
    department: str | None = Field(default=None, pattern=r"^(general_medicine|dermatology|cardiology|pediatrics)$")
    username: str = Field(min_length=3, max_length=30, pattern=r"^[a-z0-9._-]+$")
    password: str = Field(min_length=8, max_length=64)

    @field_validator("password")
    @classmethod
    def _pw(cls, v, info):
        bad = guard.password_problem(v, (info.data or {}).get("username", ""))
        if bad: raise ValueError(bad)
        return v


@app.get("/ui/me")
def me(authorization: str = Header(default="")):
    p = _principal(authorization); u = svc_client.REGISTRY["identity"].state.store.get("users", p.sub) or {}
    name = u.get("display_name")
    if not name and p.staff_id:
        d = svc_client.REGISTRY["doctor_staff"].state.store.get("doctors", p.staff_id); name = d and d["name"]
    return {"username": p.sub, "role": p.role, "name": name or p.sub}


@app.get("/ui/admin/staff")
def staff_list(authorization: str = Header(default="")):
    _admin(authorization)
    docs = {d["id"]: d for d in svc_client.REGISTRY["doctor_staff"].state.store.find("doctors")}
    out = []
    for u in svc_client.REGISTRY["identity"].state.store.find("users"):
        if u["role"] in ("doctor", "receptionist"):
            d = docs.get(u.get("staff_id") or "")
            out.append({"username": u["username"], "role": u["role"], "name": u.get("display_name") or (d["name"] if d else u["username"]), "department": d["department"] if d else None, "staff_id": u.get("staff_id")})
    return sorted(out, key=lambda r: (r["role"], r["name"]))


@app.post("/ui/admin/staff")
def staff_create(b: StaffIn, authorization: str = Header(default="")):
    _admin(authorization); users = svc_client.REGISTRY["identity"].state.store
    if users.get("users", b.username):
        raise HTTPException(409, "That username is taken, please choose another.")
    sid = None; name = b.name.strip()
    if b.role == "doctor":
        if not b.department:
            raise HTTPException(422, "Please choose a department for the doctor.")
        sid = "D-" + uuid.uuid4().hex[:6]; name = name if name.lower().startswith("dr") else f"Dr. {name}"
        r = _gw.post("/doctor_staff/v1/doctors", headers={"Authorization": authorization}, json={"id": sid, "name": name, "department": b.department})
        if r.status_code >= 400:
            raise HTTPException(r.status_code, "Could not add the doctor to the roster.")
    with users.begin() as t:
        t.insert("users", b.username, {"username": b.username, "role": b.role, "patient_id": None, "staff_id": sid, "display_name": name, "pw": _hash(b.password, os.urandom(8))}, uniq=b.username)
    telemetry.counter("sh.staff.created", role=b.role)
    return {"username": b.username, "role": b.role, "name": name, "staff_id": sid, "department": b.department}


@app.post("/ui/staff/chat")
def staff_chat(body: dict, authorization: str = Header(default="")):
    import staff_agent
    p = _principal(authorization); msg = str(body.get("message", "")).strip()[:500]
    if not msg:
        raise HTTPException(422, "Please type a question.")
    try:
        return staff_agent.ask(_gw, authorization, {"role": p.role, "staff_id": p.staff_id, "username": p.sub}, msg)
    except PermissionError as e:
        raise HTTPException(403, str(e))


@app.post("/ui/concierge/chat")
def concierge_chat(body: dict, authorization: str = Header(default="")):
    import llm_concierge
    p = _principal(authorization)
    if p.role != "patient":
        raise HTTPException(403, "The concierge is for patients. Staff can use the Assistant page.")
    r = llm_concierge.chat(_gw, {"Authorization": authorization}, body, user=p.sub)
    if "_status" in r:
        raise HTTPException(r.pop("_status"), (r.get("error") or {}).get("message", "request failed"))
    return r


@app.get("/ui/trace/{aid}")
def trace(aid: str, authorization: str = Header(default="")):
    """How far a booking has travelled through the platform (read from each service's own store)."""
    a = _gw.get(f"/appointment/v1/appointments/{aid}", headers={"Authorization": authorization})
    if a.status_code != 200:
        raise HTTPException(a.status_code, "not available")
    a = a.json(); ref = patient_ref(a["patient_id"])
    notes = [n for n in svc_client.REGISTRY["notification"].state.store.find("notifications") if n["recipient_ref"] == a["patient_id"]]
    return {"appointment": a, "notifications": [{"template": n["template"], "status": n["status"], "channel": n["channel"]} for n in notes]}


STAFF = [("dr.asha.rao", "doctor", "D-1"), ("dr.vikram.shah", "doctor", "D-2"), ("dr.meera.iyer", "doctor", "D-3"), ("dr.kabir.nair", "doctor", "D-4"),
         ("reception2", "receptionist", None), ("reception3", "receptionist", None)]
_ids = svc_client.REGISTRY["identity"].state.store
for _u, _r, _s in STAFF:
    if not _ids.get("users", _u):
        with _ids.begin() as _t:
            _t.insert("users", _u, {"username": _u, "role": _r, "patient_id": None, "staff_id": _s, "pw": _hash("Passw0rd!", os.urandom(8))}, uniq=_u)

DEMO = [("Ananya Sharma", "1992-03-14", "+919810000101", "ananya.sharma"), ("Rohan Mehta", "1987-11-02", "+919810000102", "rohan.mehta"),
        ("Fatima Khan", "1995-07-21", "+919810000103", "fatima.khan"), ("Karthik Iyer", "1979-01-30", "+919810000104", "karthik.iyer")]
for _n, _d, _p, _u in DEMO:
    try: _register(Register.model_construct(name=_n, dob=_d, phone=_p, email=None, username=_u, password="Passw0rd!", consent=True))  # seed data only: policy applies to real sign-ups
    except HTTPException: pass


_ins = svc_client.REGISTRY["insurance"].state.store
_pat = svc_client.REGISTRY["patient"].state.store
for _i, _p in enumerate(_pat.find("patients")):
    if not any(x["patient_id"] == _p["id"] for x in _ins.find("policies")):
        _ins.insert("policies", f"POL-seed{_i:03d}", {"id": f"POL-seed{_i:03d}", "patient_id": _p["id"], "insurer": ["Star Health", "HDFC Ergo", "Niva Bupa", "ICICI Lombard"][_i % 4], "policy_no": f"SH-{100200 + _i}", "coverage_limit": 200000.0, "copay_pct": 10.0, "status": "active", "created": "2026-01-01T00:00:00+00:00"})


def _esc(v): return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


METRICS_TOKEN = os.environ.get("METRICS_TOKEN", "citycare-metrics")  # Prometheus presents this; change it in any shared deployment


@app.get("/ui/prom")
def prom(authorization: str = Header(default="")):
    import hmac
    from fastapi.responses import PlainTextResponse
    if not hmac.compare_digest(authorization.replace("Bearer ", "").strip(), METRICS_TOKEN):
        telemetry.counter("sh.security.metrics_denied")
        raise HTTPException(401, "metrics token required")
    return _prom_body()


@app.get("/ui/prom_view")
def prom_view(authorization: str = Header(default="")):
    p = _principal(authorization)
    if p.role not in ("administrator", "sre"):
        raise HTTPException(403, "Only administrators and site reliability engineers can view raw metrics.")
    return _prom_body()


def _prom_body():
    """Prometheus text exposition of the platform's in-process telemetry registry (counters, gauges, histograms as summaries)."""
    from fastapi.responses import PlainTextResponse
    out, seen = [], set()
    def lab(d, extra=""):
        parts = [f'{k}="{_esc(v)}"' for k, v in d] + ([extra] if extra else [])
        return "{" + ",".join(parts) + "}" if parts else ""
    with telemetry._lock:
        items = list(telemetry._values.items())
    for (n, d), v in sorted(items, key=lambda x: x[0][0]):
        name = "smarthospital_" + re.sub(r"[^a-zA-Z0-9_]", "_", n)
        if isinstance(v, list):
            if name not in seen: out.append(f"# TYPE {name} summary"); seen.add(name)
            xs = sorted(v)
            for q in (0.5, 0.95, 0.99): out.append(f"{name}{lab(d, 'quantile=' + chr(34) + str(q) + chr(34))} {xs[int(q * (len(xs) - 1))] if xs else 0}")
            out.append(f"{name}_sum{lab(d)} {sum(xs)}"); out.append(f"{name}_count{lab(d)} {len(xs)}")
        else:
            if name not in seen: out.append(f"# TYPE {name} untyped"); seen.add(name)
            out.append(f"{name}{lab(d)} {v}")
    out.append("# TYPE smarthospital_alerts_firing gauge"); 
    try:
        from monitoring import alerts
        out.append(f"smarthospital_alerts_firing {len(alerts.evaluate())}")
    except Exception: pass
    return PlainTextResponse("\n".join(out) + "\n", media_type="text/plain; version=0.0.4")


@app.get("/ui/monitoring")
def monitoring(authorization: str = Header(default="")):
    if _principal(authorization).role not in ("administrator", "sre"):
        raise HTTPException(403, "Only administrators and site reliability engineers can view monitoring.")
    from common import telemetry
    from monitoring import alerts, dashboards as d
    http = d._rows("http.requests", ["service", "status"]); svc = sorted({k[0] for k in http})
    rows = [{"service": s, "requests": int(sum(v for k, v in http.items() if k[0] == s)), "errors_5xx": int(http.get((s, "5xx"), 0))} for s in svc]
    return {"services": rows, "alerts": alerts.evaluate(), "agent_runs": [{"agent": k[0], "status": k[1], "runs": int(v)} for k, v in d._rows("sh.agent.runs", ["agent", "status"]).items()],
            "events": {"published": int(telemetry.total("sh.events.published")), "dead_lettered": int(telemetry.total("sh.events.dead_lettered"))},
            "booked": int(telemetry.total("sh.appointments.booked"))}

@app.get("/ui/names")
def names(authorization: str = Header(default="")):
    """id -> display name only, for staff screens that must show a person instead of an id. No contact or clinical data."""
    p = _principal(authorization)
    pats = svc_client.REGISTRY["patient"].state.store.find("patients")
    telemetry.counter("sh.names.lookups", role=p.role)
    if p.role == "patient":  # a patient only ever gets their own name back
        return {x["id"]: x["name"] for x in pats if x["id"] == p.patient_id}
    return {x["id"]: x["name"] for x in pats}


@app.get("/ui/memory")
def memory_view(authorization: str = Header(default="")):
    return memory.view(_principal(authorization).sub)


@app.delete("/ui/memory")
def memory_forget(authorization: str = Header(default="")):
    u = _principal(authorization).sub; memory.forget(u); telemetry.counter("sh.memory.erased")
    return {"erased": True}


@app.post("/ui/checkin")
def checkin(body: dict, authorization: str = Header(default="")):
    """Front desk check-in: marks the appointment and issues the OPD queue token, so reception, doctor and nurse all see the patient."""
    p = _principal(authorization)
    if p.role not in ("receptionist", "administrator"):
        raise HTTPException(403, "Only reception can check patients in.")
    aid = re.sub(r"[^A-Za-z0-9-]", "", str(body.get("appointment_id", "")))[:40]; h = {"Authorization": authorization}
    r = _gw.post(f"/appointment/v1/appointments/{aid}/checkin", headers=h, json={})
    if r.status_code >= 400:
        raise HTTPException(r.status_code, (r.json().get("error") or {}).get("message", "Check-in failed"))
    a = _gw.get(f"/appointment/v1/appointments/{aid}", headers=h).json()
    t = _gw.post("/queue/v1/tokens", headers=h, json={"patient_id": a["patient_id"], "doctor_id": a["doctor_id"], "appointment_id": aid})
    return {"appointment": r.json(), "token": t.json() if t.status_code < 400 else None}


@app.get("/")
def index(): return FileResponse(os.path.join(DIST, "index.html"))
app.mount("/assets", StaticFiles(directory=os.path.join(DIST, "assets")))
app.mount("/", gateway)

import threading, llm_concierge
threading.Thread(target=llm_concierge.warm, daemon=True).start()  # load the model before the first patient message

if __name__ == "__main__":
    import uvicorn; uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")))
