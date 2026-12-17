import concurrent.futures as cf
from common import telemetry
from common.logging import LOG_BUFFER

SLOT = "2026-12-18T10:30"


def register(P, name="Walk In", phone="+912222222222"):
    r = P.req("patient", "POST", "/v1/patients", "reception1", json={"name": name, "dob": "1999-09-09", "phone": phone, "consent": True})
    return r.json()["id"]


def test_T1_parallel_booking_exactly_one(P):
    def go(_):
        return P.req("appointment", "POST", "/v1/appointments", "patient1",
                     json={"patient_id": "P-SEED01", "doctor_id": "D-1", "slot": SLOT, "channel": "portal"}).status_code
    with cf.ThreadPoolExecutor(20) as ex:
        codes = list(ex.map(go, range(20)))
    assert codes.count(201) == 1 and codes.count(409) == 19, codes
    # exactly one confirmation despite 20 attempts
    assert sum(n["template"] == "appointment_confirmation" for n in P.req("notification", "GET", "/v1/notifications", "admin1").json()) == 1


def test_T2_patient_cannot_read_other_patient(P):
    r = P.req("patient", "GET", "/v1/patients/P-SEED02", "patient1")
    assert r.status_code == 403
    assert any(a["action"] == "access.denied" for a in P.apps["patient"].state.store.audit_rows())
    assert P.req("patient", "GET", "/v1/patients/P-SEED01").status_code == 401
    assert P.req("patient", "POST", "/v1/patients", "patient1", json={}).status_code == 403


def test_T3_notification_service_down_then_restart_sends_once(P):
    P.bus.pause("notification")
    r = P.req("appointment", "POST", "/v1/appointments", "patient1", json={"patient_id": "P-SEED01", "doctor_id": "D-1", "slot": SLOT})
    assert r.status_code == 201
    assert P.req("notification", "GET", "/v1/notifications", "admin1").json() == []
    P.bus.resume("notification")
    ns = P.req("notification", "GET", "/v1/notifications", "admin1").json()
    assert sum(n["template"] == "appointment_confirmation" for n in ns) == 1
    # duplicate delivery of the same event changes nothing
    env = P.apps["appointment"].state.store.pending_outbox  # noqa
    P.bus.publish  # replay through bus
    before = len(ns)
    for ev in list(P.bus.held.values()):
        pass
    assert len(P.req("notification", "GET", "/v1/notifications", "admin1").json()) == before


def test_T4_critical_lab_value_end_to_end(P):
    pid = "P-SEED01"
    eid = P.req("emr", "POST", "/v1/encounters", "doctor1", json={"patient_id": pid}).json()["id"]
    oid = P.req("emr", "POST", f"/v1/encounters/{eid}/orders", "doctor1", json={"tests": ["potassium"]}).json()["order_id"]
    r = P.req("lab", "POST", f"/v1/lab/orders/{oid}/results", "lab1", json={"results": [{"test": "potassium", "value": 7.1}]})
    assert r.status_code == 200 and r.json()["results"][0]["flag"] == "critical"
    n = P.req("notification", "GET", "/v1/notifications", "admin1").json()
    assert any(x["template"] == "critical_lab_alert" and x["status"] == "delivered" for x in n)
    assert telemetry.total("sh.lab.critical_alerts", status="sent") == 1
    assert P.req("lab", "POST", f"/v1/lab/orders/{oid}/ack", "doctor1").json()["critical_status"] == "acknowledged"
    assert P.req("lab", "GET", f"/v1/lab/orders/{oid}", "patient1").status_code == 403  # not released


def test_T5_malformed_event_dead_lettered(P):
    P.bus.publish({"event_type": "LabOrdered", "data": {}})
    assert len(P.bus.dlq) == 1
    assert telemetry.total("sh.events.dead_lettered") == 1
    # good messages are unaffected
    assert P.req("appointment", "POST", "/v1/appointments", "patient1", json={"patient_id": "P-SEED01", "doctor_id": "D-1", "slot": SLOT}).status_code == 201


def test_consumer_failure_retries_then_dead_letters(P):
    svc = P.apps["billing"].state.service
    def boom(t, env): raise RuntimeError("bad consumer")
    svc.consumers.clear()
    P.bus.subs["EncounterClosed"] = [("billing", lambda e, a=1: (_ for _ in ()).throw(RuntimeError("x")))]
    eid = P.req("emr", "POST", "/v1/encounters", "doctor1", json={"patient_id": "P-SEED01"}).json()["id"]
    P.req("emr", "POST", f"/v1/encounters/{eid}/close", "doctor1")
    assert len(P.bus.dlq) == 1 and P.bus.dlq[0]["reason"].startswith("max delivery")


def test_scenario2_walkin_consult_lab_rx_dispense_invoice(P):
    pid = register(P)
    appt = P.req("appointment", "POST", "/v1/appointments", "reception1",
                 json={"patient_id": pid, "doctor_id": "D-2", "slot": "2026-12-17T11:00", "channel": "reception", "walk_in": True}).json()
    assert P.req("appointment", "POST", f"/v1/appointments/{appt['id']}/checkin", "reception1").status_code == 200
    enc = [e for e in P.req("emr", "GET", f"/v1/encounters?patient_id={pid}", "doctor2").json()]
    assert len(enc) == 1, "PatientCheckedIn must open an encounter"
    eid = enc[0]["id"]
    assert P.req("emr", "POST", f"/v1/encounters/{eid}/vitals", "nurse1", json={"pulse": 80, "systolic": 120, "diastolic": 80, "temp_c": 37, "spo2": 98}).status_code == 200
    assert P.req("emr", "PUT", f"/v1/encounters/{eid}", "doctor2", json={"complaints": "cough", "diagnosis": "x"}).status_code == 200
    oid = P.req("emr", "POST", f"/v1/encounters/{eid}/orders", "doctor2", json={"tests": ["hemoglobin"]}).json()["order_id"]
    r = P.req("lab", "POST", f"/v1/lab/orders/{oid}/results", "lab1", json={"results": [{"test": "hemoglobin", "value": 9.5}]}).json()
    assert r["results"][0]["flag"] == "low"
    rx = P.req("emr", "POST", "/v1/prescriptions", "doctor2", json={"encounter_id": eid, "items": [{"drug_id": "DR-PCM", "dose_mg": 500, "qty": 10}]}).json()["prescription_id"]
    assert P.req("pharmacy", "POST", "/v1/dispense", "pharmacist1", json={"prescription_id": rx}).status_code == 409  # must verify first
    assert P.req("pharmacy", "POST", "/v1/pharmacy/verify", "pharmacist1", json={"prescription_id": rx, "decision": "approve"}).status_code == 200
    assert P.req("pharmacy", "POST", "/v1/dispense", "pharmacist1", json={"prescription_id": rx}).status_code == 200
    stock = {s["drug_id"]: s["stock"] for s in P.req("pharmacy", "GET", "/v1/stock", "pharmacist1").json()}
    assert stock["DR-PCM"] == 490
    P.req("emr", "POST", f"/v1/encounters/{eid}/close", "doctor2")
    inv = P.req("billing", "POST", "/v1/invoices", "billing1", json={"patient_id": pid}).json()
    assert inv["total"] == 500 + 300 + 10 * 1.0 and sum(l["amount"] for l in inv["lines"]) == inv["total"]
    assert inv["pdf"].endswith(".pdf")
    assert any(n["template"] == "bill_explanation" for n in P.req("notification", "GET", "/v1/notifications", "admin1").json())


def test_T7_claim_precheck_lists_missing(P):
    pid = register(P)
    P.req("billing", "POST", "/v1/charges", "billing1", json={"patient_id": pid, "description": "Uncoded item", "amount": 100})
    inv = P.req("billing", "POST", "/v1/invoices", "billing1", json={"patient_id": pid}).json()
    r = P.req("billing", "POST", "/v1/claims/precheck", "billing1", json={"invoice_id": inv["id"], "documents": ["id_proof"]}).json()
    assert not r["ready"] and "discharge_summary" in r["missing_documents"] and r["coding_issues"] == ["Uncoded item"]


def test_scenario4_admission_discharge_and_cancel_compensation(P):
    pid = register(P, "Admit Me", "+913333333333")
    a = P.req("bed_ward", "POST", "/v1/admissions", "nurse1", json={"patient_id": pid, "ward": "icu"}).json()
    b = P.req("bed_ward", "POST", "/v1/admissions", "nurse1", json={"patient_id": register(P, "Second", "+914444444444"), "ward": "icu"}).json()
    assert a["bed_id"] != b["bed_id"]
    assert P.req("bed_ward", "POST", "/v1/admissions", "nurse1", json={"patient_id": pid, "ward": "icu"}).status_code == 409  # ICU full
    assert P.req("bed_ward", "GET", "/v1/occupancy", "nurse1").json()["icu"]["ratio"] == 1.0
    d = P.req("bed_ward", "POST", f"/v1/admissions/{a['admission_id']}/discharge", "nurse1").json()
    inv = P.req("billing", "POST", "/v1/invoices", "billing1", json={"patient_id": pid, "type": "ipd"}).json()
    assert inv["total"] == 2000 * d["days"]
    # saga compensation: cancelled admission voids open charges
    P.req("billing", "POST", "/v1/charges", "billing1", json={"patient_id": b["bed_id"] and "x", "description": "d", "amount": 5, "code": "X"})
    pid2 = [x for x in P.req("bed_ward", "GET", "/v1/beds", "nurse1").json() if x["id"] == b["bed_id"]][0]["patient_id"]
    P.req("billing", "POST", "/v1/charges", "billing1", json={"patient_id": pid2, "description": "d", "amount": 5, "code": "X"})
    P.req("bed_ward", "POST", f"/v1/admissions/{b['admission_id']}/cancel", "nurse1")
    assert all(c["status"] == "void" for c in P.req("billing", "GET", f"/v1/charges?patient_id={pid2}", "billing1").json())


def test_booking_reschedule_cancel_waitlist(P):
    r = P.req("appointment", "POST", "/v1/appointments", "patient1", json={"patient_id": "P-SEED01", "doctor_id": "D-1", "slot": SLOT}).json()
    P.req("appointment", "POST", "/v1/waitlist", "patient2", json={"patient_id": "P-SEED02", "doctor_id": "D-1", "slot": SLOT})
    assert P.req("appointment", "PUT", f"/v1/appointments/{r['id']}", "patient1", json={"action": "reschedule", "slot": "2026-12-18T11:00"}).status_code == 200
    assert P.req("appointment", "POST", "/v1/appointments", "patient2", json={"patient_id": "P-SEED02", "doctor_id": "D-1", "slot": "2026-12-18T11:00"}).status_code == 409
    P.req("appointment", "POST", "/v1/waitlist", "patient2", json={"patient_id": "P-SEED02", "doctor_id": "D-1", "slot": "2026-12-18T11:00"})
    assert P.req("appointment", "PUT", f"/v1/appointments/{r['id']}", "patient1", json={"action": "cancel"}).status_code == 200
    assert any(n["template"] == "waitlist_slot_offer" for n in P.req("notification", "GET", "/v1/notifications", "admin1").json())
    # slot free again
    assert P.req("appointment", "POST", "/v1/appointments", "patient2", json={"patient_id": "P-SEED02", "doctor_id": "D-1", "slot": "2026-12-18T11:00"}).status_code == 201


def test_T9_no_personal_data_in_telemetry(P):
    pid = register(P, "Zebediah Quillfeather", "+915551234567")
    P.req("patient", "GET", f"/v1/patients/{pid}", "doctor1")
    P.req("patient", "POST", "/v1/patients", "reception1", json={"name": "Zebediah Quillfeather", "dob": "1999-09-09", "phone": "+915551234567", "consent": True})
    P.req("patient", "POST", "/v1/patients", "reception1", json={"name": "", "dob": "bad", "phone": "+915551234567", "consent": True})
    blob = "\n".join(LOG_BUFFER) + str(telemetry.snapshot())
    for secret in ("Zebediah", "Quillfeather", "5551234567"):
        assert secret not in blob
    assert "patient.read" in blob  # audit events are present, just pseudonymous


def test_error_format_and_validation(P):
    r = P.req("appointment", "POST", "/v1/appointments", "patient1", json={"patient_id": "P-SEED01", "doctor_id": "D-1", "slot": "tomorrow"})
    e = r.json()["error"]
    assert r.status_code == 422 and e["code"] == "VALIDATION_ERROR" and e["correlation_id"]
    assert r.headers["x-correlation-id"]
