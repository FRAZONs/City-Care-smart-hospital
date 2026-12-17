"""Renders the six dashboards of spec 7.6 from live telemetry (local equivalent of the Azure Workbooks in infra/monitoring)."""
import collections, html, json
from common import telemetry
from common.logging import LOG_BUFFER

CSS = """body{font-family:Segoe UI,Arial,sans-serif;background:#f4f6fa;margin:0;color:#1b2a41}
h1{background:#1f3864;color:#fff;margin:0;padding:18px 28px;font-size:22px}.sub{padding:8px 28px;color:#555;font-size:13px}
.grid{display:grid;grid-template-columns:repeat(2,1fr);gap:16px;padding:16px 28px}.card{background:#fff;border:1px solid #d5dbe6;border-radius:6px;padding:14px}
.card h3{margin:0 0 10px;font-size:14px;color:#1f3864}table{width:100%;border-collapse:collapse;font-size:12.5px}td,th{padding:4px 6px;border-bottom:1px solid #eef1f6;text-align:left}
.bar{background:#2e75b6;height:12px;border-radius:2px}.kpi{font-size:26px;font-weight:600;color:#1f3864}.warn{color:#b42318;font-weight:600}.ok{color:#067647;font-weight:600}
.nav{padding:0 28px 6px}.nav span{display:inline-block;margin-right:10px;padding:3px 9px;background:#e5ebf5;border-radius:3px;font-size:12px}.nav .on{background:#1f3864;color:#fff}"""


def _rows(name, by=None):
    agg = collections.Counter()
    for (n, d), v in list(telemetry._values.items()):
        if n == name and not isinstance(v, list):
            agg[tuple(dict(d).get(k, "") for k in (by or []))] += v
    return agg


def _hs(name, by):
    out = {}
    for (n, d), v in list(telemetry._values.items()):
        if n == name and isinstance(v, list):
            k = tuple(dict(d).get(x, "") for x in by); out.setdefault(k, []).extend(v)
    return out


def pct(vals, q):
    vals = sorted(vals); return round(vals[int(q * (len(vals) - 1))], 1) if vals else 0


def table(head, rows, bar=None):
    mx = max([r[bar] for r in rows] or [1]) if bar is not None else 1
    h = "".join(f"<th>{html.escape(str(x))}</th>" for x in head) + ("<th></th>" if bar is not None else "")
    b = ""
    for r in rows:
        b += "<tr>" + "".join(f"<td>{html.escape(str(x))}</td>" for x in r)
        if bar is not None:
            b += f"<td style='width:30%'><div class='bar' style='width:{max(2, 100 * float(r[bar]) / (mx or 1))}%'></div></td>"
        b += "</tr>"
    return f"<table><tr>{h}</tr>{b or '<tr><td>no data</td></tr>'}</table>"


def card(title, body): return f"<div class='card'><h3>{html.escape(title)}</h3>{body}</div>"
def kpi(label, val, cls=""): return f"<div><div class='kpi {cls}'>{val}</div><div>{html.escape(label)}</div></div>"


def audit_counts():
    c = collections.Counter(); role = collections.Counter()
    for l in LOG_BUFFER:
        try: d = json.loads(l)
        except Exception: continue
        if d.get("audit"): c[d["event"]] += 1
        if d.get("event") == "access.denied": role[(d.get("user_role") or "anonymous", d.get("error_code"))] += 1
    return c, role


def dashboards(bus=None, fired=None) -> dict:
    http = _rows("http.requests", ["service", "status"])
    svcs = sorted({k[0] for k in http})
    dur = _hs("http.duration_ms", ["service", "operation"])
    d1 = [card("Request rate and failures per service", table(["service", "total", "failed (5xx)", "failure rate"],
          [[s, int(sum(v for k, v in http.items() if k[0] == s)), int(http.get((s, "5xx"), 0)),
            f"{100 * http.get((s, '5xx'), 0) / max(1, sum(v for k, v in http.items() if k[0] == s)):.1f}%"] for s in svcs], bar=1)),
          card("p95 latency per service (ms)", table(["service", "p95 ms", "calls"], [[s, pct(sum((v for k, v in dur.items() if k[0] == s), []), .95), sum(len(v) for k, v in dur.items() if k[0] == s)] for s in svcs], bar=1)),
          card("Availability / SLO (gateway success)", kpi("successful requests", f"{100 * (1 - http.get(('gateway', '5xx'), 0) / max(1, sum(v for k, v in http.items() if k[0] == 'gateway'))):.2f}%", "ok") + "<div>SLO target 99.5 percent over 30 days</div>"),
          card("Alerts firing", table(["alert", "severity", "detail"], [[a["alert"], a["severity"], a["detail"]] for a in (fired or [])]) if fired else "<span class='ok'>none firing</span>")]
    slow = sorted(([k[1], len(v), pct(v, .95)] for k, v in dur.items()), key=lambda r: -r[2])[:8]
    d2 = [card("Top slow operations (p95 ms)", table(["operation", "calls", "p95 ms"], slow, bar=2)),
          card("Error codes by operation", table(["error", "count"], [[k, v] for k, v in collections.Counter(json.loads(l).get("error_code") for l in LOG_BUFFER if '"error_code"' in l).items()])),
          card("Booking latency SLI", kpi("p95 POST /v1/appointments (ms)", pct(dur.get(("appointment", "POST /v1/appointments"), []), .95)) + "<div>SLO: 95 percent under 800 ms</div>")]
    occ = _rows("sh.beds.occupancy_ratio", ["ward"])
    g = {k[0]: v for (n, d), v in telemetry._values.items() if n == "sh.beds.occupancy_ratio" for k in [tuple(dict(d).values())]}
    d3 = [card("Appointments booked by channel and department", table(["channel", "department", "count"], [[*k, int(v)] for k, v in _rows("sh.appointments.booked", ["channel", "department"]).items()], bar=2)),
          card("No-shows", kpi("no-shows recorded", int(telemetry.total("sh.appointments.noshow")))),
          card("OPD wait time (ms) and lab turnaround (ms)", table(["metric", "p50", "p95", "n"], [["sh.opd.wait_ms", pct(sum(_hs("sh.opd.wait_ms", ["department"]).values(), []), .5), pct(sum(_hs("sh.opd.wait_ms", ["department"]).values(), []), .95), sum(len(v) for v in _hs("sh.opd.wait_ms", ["department"]).values())],
                ["sh.lab.turnaround_ms", pct(sum(_hs("sh.lab.turnaround_ms", ["test_group"]).values(), []), .5), pct(sum(_hs("sh.lab.turnaround_ms", ["test_group"]).values(), []), .95), sum(len(v) for v in _hs("sh.lab.turnaround_ms", ["test_group"]).values())]])),
          card("Critical lab alerts (sent / acknowledged / late)", table(["status", "count"], [[k[0], int(v)] for k, v in _rows("sh.lab.critical_alerts", ["status"]).items()])),
          card("Bed occupancy by ward", table(["ward", "ratio"], [[w, v] for w, v in g.items()], bar=1)),
          card("Stock alerts and invoices", table(["metric", "count"], [["sh.pharmacy.stock_low", int(telemetry.total("sh.pharmacy.stock_low"))], ["sh.invoices.generated", int(telemetry.total("sh.invoices.generated"))], ["sh.prescriptions.issued", int(telemetry.total("sh.prescriptions.issued"))]]))]
    pub, con = _rows("sh.events.published", ["event_type"]), _rows("sh.events.consumed", ["event_type"])
    held = sum(len(v) for v in getattr(bus, "held", {}).values()) if bus else 0
    d4 = [card("Published versus consumed by event type", table(["event", "published", "consumed"], [[e[0], int(pub[e]), int(con.get(e, 0))] for e in sorted(pub)], bar=1)),
          card("Dead-letter and backlog", kpi("dead-lettered", int(telemetry.total("sh.events.dead_lettered")), "warn" if telemetry.total("sh.events.dead_lettered") else "ok") + kpi("held for stopped consumers (backlog)", held, "warn" if held else "ok")),
          card("Event end-to-end latency (ms)", table(["event", "p95 ms", "n"], [[k[0], pct(v, .95), len(v)] for k, v in _hs("sh.events.latency_ms", ["event_type"]).items()], bar=1)),
          card("SLO: events processed without dead-lettering", kpi("target 99.9 percent", f"{100 * (1 - telemetry.total('sh.events.dead_lettered') / max(1, telemetry.total('sh.events.published'))):.2f}%"))]
    runs = _rows("sh.agent.runs", ["agent", "status"]); ad = _hs("sh.agent.duration_ms", ["agent"])
    d5 = [card("Agent runs by status", table(["agent", "status", "runs"], [[*k, int(v)] for k, v in sorted(runs.items())], bar=2)),
          card("Agent duration p50 / p95 (ms)", table(["agent", "p50", "p95"], [[k[0], pct(v, .5), pct(v, .95)] for k, v in ad.items()], bar=2)),
          card("Guardrail blocks by rule", table(["agent", "rule", "blocks"], [[*k, int(v)] for k, v in _rows("sh.agent.guardrail_blocks", ["agent", "rule"]).items()], bar=2)),
          card("Human approvals", table(["agent", "outcome", "count"], [[*k, int(v)] for k, v in _rows("sh.agent.approvals", ["agent", "outcome"]).items()])),
          card("LLM tokens (Azure OpenAI) and errors", table(["deployment", "kind", "agent", "tokens"], [[*k, int(v)] for k, v in _rows("sh.llm.tokens", ["deployment", "kind", "agent"]).items()]) + table(["code", "errors"], [[k[0], int(v)] for k, v in _rows("sh.llm.errors", ["code"]).items()])),
          card("RAG", kpi("empty-result retrievals", int(telemetry.total("sh.rag.empty"))))]
    auth = _rows("sh.auth.failures", ["reason", "service"]); ac, role = audit_counts()
    d6 = [card("Failed logins and token errors", table(["reason", "service", "count"], [[*k, int(v)] for k, v in auth.items()], bar=2)),
          card("Forbidden (403) and invalid (401) by role", table(["role", "code", "count"], [[*k, v] for k, v in role.items()], bar=2)),
          card("Audit events (restricted data access) by action", table(["audit event", "count"], [[k, v] for k, v in sorted(ac.items(), key=lambda x: -x[1])[:12]], bar=1)),
          card("Suspicious-access rule", kpi("denied accesses in window", sum(role.values()), "warn" if sum(role.values()) > 10 else "ok") + "<div>Alert: more than 10 in 5 minutes</div>")]
    names = ["1 Platform and Service Health", "2 API and Dependency Performance", "3 Clinical Operations", "4 Messaging and Workflow", "5 Agents and LLM", "6 Security and Audit"]
    pages = {}
    for i, (n, cards) in enumerate(zip(names, [d1, d2, d3, d4, d5, d6])):
        nav = "".join(f"<span class='{'on' if i == j else ''}'>{x}</span>" for j, x in enumerate(names))
        pages[n] = f"<html><head><meta charset='utf-8'><style>{CSS}</style></head><body><h1>Smart Hospital Platform - {n}</h1><div class='sub'>Live telemetry, synthetic data only. Time range: this run. Telemetry contains no names, contact details or clinical text.</div><div class='nav'>{nav}</div><div class='grid'>{''.join(cards)}</div></body></html>"
    return pages
