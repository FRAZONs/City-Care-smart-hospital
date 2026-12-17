"""Event bus backends: local (in-process, default), http (docker-compose event hub), servicebus (Azure).
Same semantics everywhere: at-least-once, bounded retries with backoff, dead-letter queue, pause/resume for drills."""
import json, threading, time
from common import telemetry
from common.catalogue import CATALOGUE, ENVELOPE
from common.config import env
from common.errors import AppError, PoisonMessage
from common.logging import log

MAX_DELIVERY = int(env("MAX_DELIVERY", "3"))


def validate_envelope(e: dict) -> None:
    if not isinstance(e, dict) or any(k not in e for k in ENVELOPE) or not isinstance(e["data"], dict):
        raise PoisonMessage("malformed envelope")
    spec = CATALOGUE.get(e["event_type"])
    if not spec:
        raise PoisonMessage("unknown event type")
    missing = [f for f in spec[2] if f not in e["data"]]
    if missing:
        raise PoisonMessage(f"missing fields {missing}")


class LocalBus:
    def __init__(self):
        self.subs: dict[str, list] = {}      # event_type -> [(service, fn)]
        self.paused: set[str] = set()
        self.held: dict[str, list] = {}      # service -> [(fn, envelope)]
        self.dlq: list[dict] = []
        self._l = threading.Lock()

    def subscribe(self, service, event_type, fn):
        self.subs.setdefault(event_type, []).append((service, fn))

    def publish(self, envelope: dict):
        try:
            validate_envelope(envelope)
            targets = list(self.subs.get(envelope["event_type"], []))
        except PoisonMessage as e:  # nobody can process it: dead-letter at the topic level
            self._dead("topic", envelope, str(e)); return
        for service, fn in targets:
            if service in self.paused:
                self.held.setdefault(service, []).append((fn, envelope)); continue
            self.deliver(service, fn, envelope)

    def deliver(self, service, fn, envelope):
        for attempt in range(1, MAX_DELIVERY + 1):
            try:
                t0 = time.time()
                fn(envelope, attempt)
                telemetry.histogram("sh.events.latency_ms", (time.time() - t0) * 1000, event_type=envelope["event_type"])
                return
            except PoisonMessage as e:
                return self._dead(service, envelope, str(e))
            except Exception as e:  # transient: retry with backoff
                log("event.retry", "WARNING", event_type=envelope["event_type"], error_code="DEP_UNAVAILABLE")
                time.sleep(float(env("RETRY_BACKOFF_S", "0")) * attempt)
        self._dead(service, envelope, "max delivery count exceeded")

    def _dead(self, service, envelope, reason):
        self.dlq.append({"service": service, "reason": reason, "envelope": envelope})
        telemetry.counter("sh.events.dead_lettered", event_type=str((envelope or {}).get("event_type", "unknown")), service=service)
        log("event.dead_lettered", "ERROR", error_code="EVENT_DEAD_LETTER", event_type=str((envelope or {}).get("event_type", "unknown")))

    # drill helpers: "stop the Lab Service container"
    def pause(self, service): self.paused.add(service)

    def resume(self, service):
        self.paused.discard(service)
        for fn, env_ in self.held.pop(service, []):
            self.deliver(service, fn, env_)

    def replay_dlq(self):
        items, self.dlq = self.dlq, []
        for it in items:
            self.publish(it["envelope"])


class HttpBus:
    """docker-compose: publish to the event hub service, which fans out to consumers' /internal/events."""
    def __init__(self, url): self.url = url
    def subscribe(self, *a): pass  # subscriptions come from the catalogue inside the hub

    def publish(self, envelope):
        import httpx
        try:
            httpx.post(f"{self.url}/publish", json=envelope, timeout=5).raise_for_status()
        except Exception:
            raise AppError("EVENT_PUBLISH_FAILED", "event hub unavailable")


class ServiceBusBus:
    """Azure Service Bus topic per event type. Not exercised by the local tests; managed identity auth."""
    def __init__(self, namespace):
        from azure.servicebus import ServiceBusClient
        cs = env("SERVICEBUS_CONNECTION_STRING")
        if cs:
            self.client = ServiceBusClient.from_connection_string(cs)
        else:  # managed identity
            from azure.identity import DefaultAzureCredential
            self.client = ServiceBusClient(namespace, DefaultAzureCredential())
        self.handlers: dict[tuple, object] = {}

    def subscribe(self, service, event_type, fn):
        self.handlers[(service, event_type)] = fn
        threading.Thread(target=self._pump, args=(service, event_type, fn), daemon=True).start()

    def publish(self, envelope):
        from azure.servicebus import ServiceBusMessage
        try:
            with self.client.get_topic_sender(topic_name="domain-events") as s:
                s.send_messages(ServiceBusMessage(json.dumps(envelope), message_id=envelope["event_id"],
                                                  application_properties={"event_type": envelope["event_type"]}))
        except Exception:
            raise AppError("EVENT_PUBLISH_FAILED", "service bus unavailable")

    def _pump(self, service, event_type, fn):
        while True:  # reconnect forever; the broker handles retries and dead-lettering after the max delivery count
            try:
                with self.client.get_subscription_receiver("domain-events", f"{service}--{event_type}") as r:
                    for msg in r:
                        try:
                            fn(json.loads(str(msg)), (msg.delivery_count or 0) + 1); r.complete_message(msg)
                        except PoisonMessage:
                            telemetry.counter("sh.events.dead_lettered", event_type=event_type, service=service)
                            r.dead_letter_message(msg, reason="poison")
                        except Exception:
                            r.abandon_message(msg)
            except Exception:
                log("servicebus.receiver_restart", "ERROR", error_code="DEP_UNAVAILABLE", event_type=event_type)
                time.sleep(5)


_bus = None


def get_bus():
    global _bus
    if _bus is None:
        mode = env("BUS_MODE", "local")
        _bus = HttpBus(env("EVENTHUB_URL", "http://eventhub:8080")) if mode == "http" else \
            ServiceBusBus(env("SERVICEBUS_NAMESPACE")) if mode == "servicebus" else LocalBus()
    return _bus


def reset_bus():
    global _bus
    _bus = None
