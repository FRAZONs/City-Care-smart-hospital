import datetime
from fastapi import Depends
from pydantic import BaseModel, Field
from common import telemetry
from common.auth import Principal, require_role
from common.errors import AppError
from common.logging import log
from common.service import Service
from common.store import new_id, now

SEND = require_role("administrator", "doctor", "nurse", "receptionist", "billing_officer", "pharmacist")


class NotifyIn(BaseModel):
    recipient_ref: str
    channel: str = Field(default="sms", pattern="^(sms|email)$")
    template: str = Field(max_length=50)


def mock_provider(channel: str, recipient_ref: str, template: str) -> None:
    """Mock SMS/email provider: no real delivery, no contact details handled in this service."""
    return None


def create_app():
    svc = Service("notification"); app, store = svc.app, svc.store
    svc.provider = mock_provider
    app.state.provider_holder = svc

    def deliver(n: dict) -> dict:
        for attempt in range(1, 4):  # retry with backoff (zero delay locally)
            try:
                svc.provider(n["channel"], n["recipient_ref"], n["template"])
                n.update(status="delivered", attempts=attempt, delivered_at=now())
                break
            except Exception:
                n.update(status="retrying", attempts=attempt)
        else:
            n["status"] = "failed"
            log("notification.failed", "ERROR", error_code="DEP_UNAVAILABLE")
        with store.begin() as t:
            t.update("notifications", n["id"], n)
            if n["status"] == "failed":
                t.insert("failed_work", new_id("FW"), {"kind": "notification", "notification_id": n["id"], "status": "open"})
        return n

    def notify(t, recipient, template, event_id, channel="sms", due_at=None, key=None, data=None):
        nid = new_id("N")
        n = {"recipient_ref": recipient, "channel": channel, "template": template, "event_id": event_id,
             "status": "scheduled" if due_at else "pending", "due_at": due_at, "attempts": 0, "data": data or {}}
        t.insert("notifications", nid, n, uniq=key or f"{event_id}|{template}|{recipient}")
        return {**n, "id": nid}

    pending: list = []  # deliveries performed after the consuming tx commits

    def after(handler):
        def wrapped(t, env):
            made = handler(t, env) or []
            for n in made:
                if n["status"] == "pending":
                    pending.append(n)
        return wrapped

    def run_pending():
        while pending:
            deliver(pending.pop(0))

    def reg(et):
        def deco(fn):
            inner = svc.consume(et)(after(fn))
            base = svc.consumers[et]
            def with_send(env, attempt=1):
                base(env, attempt); run_pending()
            svc.consumers[et] = with_send
            svc.bus.subscribe  # (bus subscription was registered with `base`; wrap it for delivery)
            _rewire(et, with_send)
            return fn
        return deco

    def _rewire(et, fn):
        subs = svc.bus.subs.get(et) if hasattr(svc.bus, "subs") else None
        if subs is not None:
            svc.bus.subs[et] = [(s, fn if s == "notification" else f) for s, f in subs]

    def reminders(t, env, d):
        slot = datetime.datetime.fromisoformat(d["slot"])
        out = []
        for hours in (24, 2):
            due = (slot - datetime.timedelta(hours=hours)).isoformat()
            out.append(notify(t, d["patient_id"], f"reminder_{hours}h", env["event_id"], due_at=due, key=f"{d['appointment_id']}|reminder_{hours}h|{d['slot']}"))
        return out

    @reg("PatientRegistered")
    def _(t, env): return [notify(t, env["data"]["patient_id"], "welcome", env["event_id"])]

    @reg("AppointmentBooked")
    def _(t, env):
        d = env["data"]
        return [notify(t, d["patient_id"], "appointment_confirmation", env["event_id"])] + reminders(t, env, d)

    @reg("AppointmentRescheduled")
    def _(t, env):
        d = env["data"]
        for r in t.find("notifications", status="scheduled"):
            if r["data"].get("appointment_id") == d["appointment_id"] or r["event_id"] == env["event_id"]:
                pass
        return [notify(t, d["patient_id"], "appointment_rescheduled", env["event_id"])] + reminders(t, env, d)

    @reg("AppointmentCancelled")
    def _(t, env):
        d = env["data"]; out = [notify(t, d["patient_id"], "appointment_cancelled", env["event_id"])]
        if d.get("offered_to"):
            out.append(notify(t, d["offered_to"], "waitlist_slot_offer", env["event_id"]))
        return out

    @reg("LabResultReady")
    def _(t, env): return [notify(t, env["data"].get("doctor_id") or "doctor", "lab_result_ready", env["event_id"])]

    @reg("CriticalLabValueDetected")
    def _(t, env):
        telemetry.counter("sh.lab.critical_alerts", status="sent")
        return [notify(t, env["data"].get("doctor_id") or "doctor", "critical_lab_alert", env["event_id"], key=f"{env['event_id']}|critical")]

    @reg("StockBelowReorderLevel")
    def _(t, env): return [notify(t, "pharmacy-admin", "low_stock", env["event_id"], channel="email", key=f"{env['event_id']}|low_stock")]

    @reg("PatientAdmitted")
    def _(t, env): return [notify(t, env["data"]["patient_id"], "admission_notice", env["event_id"])]

    @reg("PatientDischarged")
    def _(t, env):
        return [notify(t, env["data"]["patient_id"], "discharge_instructions", env["event_id"])] if not env["data"].get("cancelled") else []

    @reg("InvoiceGenerated")
    def _(t, env): return [notify(t, env["data"]["patient_id"], "bill_explanation", env["event_id"])]

    @reg("PaymentReceived")
    def _(t, env): return [notify(t, env["data"]["patient_id"], "payment_receipt", env["event_id"])]

    @app.post("/v1/notifications", status_code=201)
    def send(b: NotifyIn, p: Principal = Depends(SEND)):
        with store.begin() as t:
            n = notify(t, b.recipient_ref, b.template, new_id("M"), b.channel)
        return deliver(n)

    @app.get("/v1/notifications/{nid}")
    def get(nid: str, p: Principal = Depends(SEND)):
        n = store.get("notifications", nid)
        if not n:
            raise AppError("NOT_FOUND", "notification not found")
        return n

    @app.get("/v1/notifications")
    def list_(recipient: str | None = None, p: Principal = Depends(SEND)):
        return [n for n in store.find("notifications") if not recipient or n["recipient_ref"] == recipient]

    @app.post("/v1/reminders/run")
    def run_due(now_: str | None = None, p: Principal = Depends(require_role("administrator"))):
        cutoff = now_ or datetime.datetime.now().isoformat(timespec="minutes")
        sent = 0
        for n in store.find("notifications", status="scheduled"):
            if n["due_at"] <= cutoff:
                deliver(n); sent += 1
        return {"sent": sent}

    @app.get("/v1/failed-work")
    def failed(p: Principal = Depends(require_role("administrator"))):
        return store.find("failed_work", status="open")

    @app.post("/v1/failed-work/{fid}/redrive")
    def redrive(fid: str, p: Principal = Depends(require_role("administrator"))):
        w = store.get("failed_work", fid)
        if not w:
            raise AppError("NOT_FOUND", "no such work item")
        n = deliver(store.get("notifications", w["notification_id"]))
        if n["status"] == "delivered":
            store.update("failed_work", fid, {**w, "status": "done"})
        return n

    return svc.register()
