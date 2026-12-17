def test_boot_and_flow(P):
    for s in P.apps:
        assert P.req(s, "GET", "/health").status_code == 200
        assert P.req(s, "GET", "/ready").status_code == 200
    r = P.req("patient", "POST", "/v1/patients", "reception1", json={"name": "Zed Test", "dob": "2000-02-02", "phone": "+911111111111", "consent": True})
    assert r.status_code == 201, r.text
    assert P.req("patient", "POST", "/v1/patients", "reception1", json={"name": "Zed Test", "dob": "2000-02-02", "phone": "+911111111111", "consent": True}).status_code == 409
    n = P.req("notification", "GET", "/v1/notifications", "admin1").json()
    assert any(x["template"] == "welcome" and x["status"] == "delivered" for x in n), n
    r = P.req("appointment", "GET", "/v1/slots/search?department=dermatology&date=2026-12-18", "patient1")
    assert r.status_code == 200 and r.json(), r.text
