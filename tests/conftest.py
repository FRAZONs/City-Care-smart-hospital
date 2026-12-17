import importlib, os, shutil, tempfile
import pytest
from starlette.testclient import TestClient
from common import client, events, telemetry, logging as clog

SERVICES = ["identity", "patient", "doctor_staff", "appointment", "emr", "lab", "pharmacy", "billing", "bed_ward", "notification"]


class Platform:
    def __init__(self):
        self.apps = {s: importlib.import_module(f"services.{s}.app").create_app() for s in SERVICES}
        from agents.service import create_agents_app, create_orchestrator_app
        self.apps["agents"] = create_agents_app(); self.apps["orchestrator"] = create_orchestrator_app()
        self.bus = events.get_bus()
        self.tokens = {}

    def login(self, user):
        if user not in self.tokens:
            r = TestClient(self.apps["identity"]).post("/v1/auth/login", json={"username": user, "password": "Passw0rd!"})
            assert r.status_code == 200, r.text
            self.tokens[user] = r.json()["access_token"]
        return {"Authorization": f"Bearer {self.tokens[user]}"}

    def req(self, svc, method, path, user=None, **kw):
        h = self.login(user) if user else {}
        return TestClient(self.apps[svc]).request(method, path, headers=h, **kw)


@pytest.fixture()
def P(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    client.reset(); events.reset_bus(); telemetry.reset(); clog.LOG_BUFFER.clear()
    yield Platform()


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Tests never call Azure and never write to the real Blob container."""
    monkeypatch.setenv("AGENT_LLM", "off"); monkeypatch.setenv("SH_BLOB", "off"); monkeypatch.delenv("SH_ENV_FILE", raising=False)


class WithGateway(Platform):
    def __init__(self):
        super().__init__()
        from services.gateway.app import create_app
        self.gw = TestClient(create_app())

    def gw_req(self, method, path, user=None, **kw):
        h = self.login(user) if user else {}
        return self.gw.request(method, path, headers={**h, **kw.pop("headers", {})}, **kw)


@pytest.fixture()
def G(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    client.reset(); events.reset_bus(); telemetry.reset(); clog.LOG_BUFFER.clear()
    yield WithGateway()
