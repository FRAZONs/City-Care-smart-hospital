"""All-in-one local run: every service, the agents, the orchestrator and the gateway in ONE process (in-process
service-to-service calls, local event bus). Use docker-compose.yml for the one-container-per-service topology.
  python scripts/run_local.py            # gateway on http://localhost:8000
"""
import importlib, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import uvicorn

SERVICES = ["identity", "patient", "doctor_staff", "appointment", "emr", "lab", "pharmacy", "billing", "bed_ward", "notification"]


def build():
    for s in SERVICES:
        importlib.import_module(f"services.{s}.app").create_app()
    from agents.service import create_agents_app, create_orchestrator_app
    create_agents_app(); create_orchestrator_app()
    from services.gateway.app import create_app
    return create_app()


if __name__ == "__main__":
    os.environ.setdefault("DATA_DIR", ".data")
    uvicorn.run(build(), host="127.0.0.1", port=int(os.environ.get("PORT", "8000")))
