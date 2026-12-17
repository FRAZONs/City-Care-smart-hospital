"""Local Service Bus emulator for docker-compose: topic fan-out from the catalogue, retries, dead-letter queue.
In Azure this role is played by Service Bus (topic, subscriptions, max delivery count, DLQ)."""
import threading
import httpx
from fastapi import FastAPI
from common.catalogue import CATALOGUE
from common.config import env
from common.events import MAX_DELIVERY, validate_envelope
from common.errors import PoisonMessage
from common.logging import log, setup_logging

AGENT_NAMES = {"lab_results_agent", "pharmacy_safety_agent", "clinical_docs_agent", "operations"}


def create_app():
    setup_logging("eventhub")
    app = FastAPI(title="eventhub"); dlq: list = []

    def url(name):
        return env(f"SVC_{'AGENTS' if name in AGENT_NAMES else name.upper()}_URL")

    def deliver(name, envelope):
        u = url(name)
        if not u:
            return  # consumer not deployed (e.g. operations agent is advisory only)
        for _ in range(MAX_DELIVERY):
            try:
                if httpx.post(f"{u}/internal/events", json=envelope, timeout=10).status_code < 300:
                    return
            except Exception:
                pass
        dlq.append({"service": name, "envelope": envelope, "reason": "max delivery count exceeded"})
        log("event.dead_lettered", "ERROR", error_code="EVENT_DEAD_LETTER", event_type=envelope.get("event_type"))

    @app.post("/publish", status_code=202)
    def publish(envelope: dict):
        try:
            validate_envelope(envelope)
        except PoisonMessage as e:
            dlq.append({"service": "topic", "envelope": envelope, "reason": str(e)}); return {"accepted": False}
        for name in CATALOGUE[envelope["event_type"]][1]:
            deliver(name, envelope)
        return {"accepted": True}

    @app.get("/dlq")
    def get_dlq(): return {"count": len(dlq), "items": dlq}

    @app.post("/dlq/replay")
    def replay():
        items = list(dlq); dlq.clear()
        for it in items:
            if it["service"] != "topic":
                deliver(it["service"], it["envelope"])
        return {"replayed": len(items)}

    @app.get("/health")
    def health(): return {"status": "ok"}

    return app
