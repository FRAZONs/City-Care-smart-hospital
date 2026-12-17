"""Seeds a realistic hospital day (synthetic people only) into a RUNNING CityCare server, over its public API. Safe to re-run.
   python frontend/demo_data.py [http://127.0.0.1:8000]"""
import datetime, sys, httpx
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"; c = httpx.Client(base_url=BASE, timeout=60)


def login(u):
    r = c.post("/identity/v1/auth/login", json={"username": u, "password": "Passw0rd!"}); r.raise_for_status(); return {"Authorization": "Bearer " + r.json()["access_token"]}


H = {u: login(u) for u in ("reception1", "doctor1", "nurse1", "billing1", "admin1", "ananya.sharma", "rohan.mehta", "fatima.khan", "karthik.iyer", "dr.asha.rao", "dr.vikram.shah", "dr.meera.iyer")}
pat = {p["name"]: p["id"] for p in c.get("/patient/v1/patients", headers=H["reception1"]).json()}
day = lambda n: (datetime.date.today() + datetime.timedelta(days=n)).isoformat()
booked = []
PLAN = [("ananya.sharma", "Ananya Sharma", "dermatology", 0, "agent"), ("rohan.mehta", "Rohan Mehta", "cardiology", 0, "agent"), ("fatima.khan", "Fatima Khan", "general_medicine", 0, "portal"),
        ("karthik.iyer", "Karthik Iyer", "general_medicine", 0, "agent"), ("fatima.khan", "Fatima Khan", "cardiology", 1, "agent"), ("ananya.sharma", "Ananya Sharma", "general_medicine", 1, "portal"), ("rohan.mehta", "Rohan Mehta", "dermatology", 1, "agent")]
for i, (u, name, dept, d, ch) in enumerate(PLAN):
    slots = c.get(f"/appointment/v1/slots/search?department={dept}&date={day(d)}", headers=H[u]).json()
    if not slots: continue
    s = slots[(i * 2) % len(slots)]
    r = c.post("/appointment/v1/appointments", headers=H[u], json={"patient_id": pat[name], "doctor_id": s["doctor_id"], "slot": s["slot"], "channel": ch})
    if r.status_code == 201: booked.append(r.json())
print("booked", len(booked))
today = [a for a in c.get("/appointment/v1/appointments", headers=H["reception1"]).json() if a["slot"][:10] == day(0) and a["status"] == "booked"]
for a in today[:2]:
    r = c.post("/ui/checkin", headers=H["reception1"], json={"appointment_id": a["id"]}); print("checked in", a["id"], r.status_code)
for n, (who, desc, amt) in enumerate([("Ananya Sharma", "Dermatology consultation", 1200), ("Rohan Mehta", "ECG and cardiology consultation", 3500), ("Fatima Khan", "Surgical procedure deposit", 120000)]):
    r = c.post("/insurance/v1/claims", headers=H["billing1"], json={"patient_id": pat[who], "description": desc, "amount": amt}); print("claim", r.status_code, r.json().get("status"))
for who, title, ward, pr in [("Karthik Iyer", "Check vitals every 4 hours", "general", "high"), ("Fatima Khan", "Change wound dressing", "general", "normal"), ("Rohan Mehta", "Monitor blood pressure after medication", "icu", "urgent")]:
    r = c.post("/care_tasks/v1/tasks", headers=H["doctor1"], json={"patient_id": pat[who], "ward": ward, "title": title, "priority": pr}); print("task", r.status_code)
c.post("/care_tasks/v1/handover", headers=H["nurse1"], json={"ward": "general", "summary": "Bed 2 patient is stable. Dressing change due at 16:00."})
for who, to, item, urg in [("doctor1", "lab", "Urgent CBC and CRP for bed 3", "urgent"), ("nurse1", "pharmacy", "Restock IV paracetamol on the ward", "normal"), ("reception1", "housekeeping", "Clean consultation room 2", "normal")]:
    c.post("/requests/v1/requests", headers=H[who], json={"to": to, "item": item, "urgency": urg})
for u, rt, cat, cm in [("ananya.sharma", 5, "doctor", "Dr. Rao explained everything clearly. Booking through the assistant was effortless."), ("rohan.mehta", 4, "reception", "Quick check-in, short wait."), ("fatima.khan", 5, "service", "Very smooth experience from booking to consultation.")]:
    c.post("/feedback/v1/feedback", headers=H[u], json={"rating": rt, "category": cat, "comment": cm})
print("demo data ready")
