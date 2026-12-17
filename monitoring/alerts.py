"""Alert rules of spec 7.7, evaluated locally over the in-process telemetry so the incident drill can be run offline.
The same rules are deployed to Azure Monitor by infra/deploy_monitoring.sh (metric / KQL / availability alerts)."""
from common import telemetry
from common.logging import LOG_BUFFER
import json


def _p95(vals):
    vals = sorted(vals); return vals[int(0.95 * (len(vals) - 1))] if vals else 0


def _hist(name, **dims):
    out = []
    for m in telemetry._values.items():
        (n, d), v = m
        if n == name and isinstance(v, list) and all(dict(d).get(k) == x for k, x in dims.items()):
            out += v
    return out


def evaluate(bus=None) -> list[dict]:
    fired = []
    def fire(name, sev, detail): fired.append({"alert": name, "severity": sev, "detail": detail, "action_group": "ag-smarthospital"})
    # failed requests above 5 percent on any service
    for svc in {dict(d).get("service") for (n, d) in telemetry._values if n == "http.requests"} - {None}:
        tot = telemetry.total("http.requests", service=svc); bad = telemetry.total("http.requests", service=svc, status="5xx")
        if tot >= 10 and bad / tot > 0.05:
            fire("High failure rate", "Sev 2", f"{svc}: {bad:.0f}/{tot:.0f} requests failed")
    slow = _hist("http.duration_ms", service="appointment", operation="POST /v1/appointments")
    if len(slow) >= 3 and _p95(slow) > 800:
        fire("Booking latency", "Sev 3", f"p95 of POST /v1/appointments is {_p95(slow):.0f} ms (> 800)")
    if telemetry.total("sh.events.dead_lettered") > 0:
        fire("Dead-letter messages", "Sev 2", f"{telemetry.total('sh.events.dead_lettered'):.0f} dead-lettered event(s)")
    held = sum(len(v) for v in getattr(bus, "held", {}).values()) if bus else 0
    if held:
        fire("Event backlog", "Sev 2", f"{held} message(s) waiting for a stopped consumer")
    if telemetry.total("sh.lab.critical_alerts", status="late") > 0:
        fire("Critical lab alert late", "Sev 1", "critical value not acknowledged within the target time")
    errs = telemetry.total("sh.llm.errors"); runs = telemetry.total("sh.agent.runs")
    if errs and runs and errs / max(runs, 1) > 0.10 or telemetry.total("sh.llm.errors", code="429") > 0:
        fire("LLM throttling / failures", "Sev 3", f"{errs:.0f} model errors")
    if telemetry.total("sh.agent.guardrail_blocks") > 3 * 1 and telemetry.total("sh.agent.guardrail_blocks", rule="injection") > 3:
        fire("Guardrail spike", "Sev 3", f"{telemetry.total('sh.agent.guardrail_blocks'):.0f} guardrail blocks")
    denied = sum(1 for l in LOG_BUFFER if '"event": "access.denied"' in l)
    if denied > 10:
        fire("Suspicious access", "Sev 2", f"{denied} denied accesses in window")
    return fired
