from common import telemetry


def test_login_through_gateway_and_401_403(G):
    r = G.gw.post("/identity/v1/auth/login", json={"username": "patient1", "password": "Passw0rd!"})
    assert r.status_code == 200
    tok = {"Authorization": "Bearer " + r.json()["access_token"]}
    assert G.gw.get("/patient/v1/patients/P-SEED01", headers=tok).status_code == 200
    assert G.gw.get("/patient/v1/patients/P-SEED01").status_code == 401              # no token
    assert G.gw.get("/patient/v1/patients/P-SEED02", headers=tok).status_code == 403  # wrong patient scope (service-enforced)
    assert G.gw.post("/patient/v1/patients", headers=tok, json={}).status_code == 403  # wrong role
    assert G.gw.get("/nope/x", headers=tok).status_code == 404


def test_bad_logins_and_forged_tokens_are_counted(G):
    for _ in range(3):
        assert G.gw.post("/identity/v1/auth/login", json={"username": "patient1", "password": "wrong"}).status_code == 401
    for _ in range(20):
        assert G.gw.get("/patient/v1/patients/P-SEED01", headers={"Authorization": "Bearer forged.token.value"}).status_code == 401
    assert telemetry.total("sh.auth.failures", reason="bad_credentials") == 3
    assert telemetry.total("sh.auth.failures", reason="gateway_token") == 20


def test_rate_limit_and_size_limit(G, monkeypatch):
    monkeypatch.setenv("GATEWAY_RPM", "5")
    tok = G.login("patient1")
    codes = [G.gw.get("/patient/v1/patients/P-SEED01", headers=tok).status_code for _ in range(8)]
    assert codes.count(429) >= 3
    monkeypatch.setenv("GATEWAY_RPM", "600"); monkeypatch.setattr("services.gateway.app.MAX_BODY", 50)
    assert G.gw.post("/patient/v1/patients", headers=G.login("reception1"), content=b"x" * 100).status_code == 413


def test_one_trace_and_correlation_id_across_gateway_orchestrator_agent_tools_services(G):
    telemetry.SPANS.clear()
    r = G.gw_req("POST", "/orchestrator/v1/chat", "patient1", json={"message": "I need a skin doctor tomorrow"}, headers={"x-correlation-id": "c-test42"})
    assert r.status_code == 200 and r.headers["x-correlation-id"] == "c-test42"
    traces = {}
    for s in telemetry.SPANS:
        traces.setdefault(s["trace_id"], set()).add(s["name"])
    best = max(traces.values(), key=len)
    assert {"gateway.request", "agent.run", "guardrail.check", "tool.call"} <= best, traces
    assert len(traces) == 1, f"expected a single trace, got {len(traces)}"
    from common.logging import LOG_BUFFER
    assert sum('"correlation_id": "c-test42"' in l for l in LOG_BUFFER) > 5  # logs join on the correlation id


def test_event_spans_continue_the_trace(G):
    telemetry.SPANS.clear()
    G.gw_req("POST", "/appointment/v1/appointments", "patient1", json={"patient_id": "P-SEED01", "doctor_id": "D-1", "slot": "2026-12-18T09:00"})
    names = {s["name"] for s in telemetry.SPANS}
    assert {"gateway.request", "event.publish", "event.consume"} <= names
    assert len({s["trace_id"] for s in telemetry.SPANS}) == 1
