"""Optional: call a billing/lab explanation agent hosted in Foundry Agent Service (spec phase 14, step 4).
Enabled only when AGENT_FOUNDRY=on and FOUNDRY_PROJECT_ENDPOINT + FOUNDRY_AGENT_ID are set. Authentication uses
DefaultAzureCredential (managed identity in Azure). Verify method names against the azure-ai-projects version you install.
Falls back to the self-hosted agent on any failure, so the platform never depends on it."""
from common.config import env
from common import azure, telemetry
import time


def enabled() -> bool:
    azure.load_env_file()
    return env("AGENT_FOUNDRY", "off") == "on" and bool(env("FOUNDRY_PROJECT_ENDPOINT") and env("FOUNDRY_AGENT_ID"))


def explain(facts: str) -> str | None:
    if not enabled():
        return None
    t0 = time.time()
    try:
        from azure.ai.projects import AIProjectClient
        from azure.identity import DefaultAzureCredential
        client = AIProjectClient(endpoint=env("FOUNDRY_PROJECT_ENDPOINT"), credential=DefaultAzureCredential())
        with telemetry.span("llm.call", deployment="foundry-agent", agent="billing_insurance"):
            r = client.get_openai_client().responses.create(
                input=facts, extra_body={"agent": {"name": env("FOUNDRY_AGENT_ID"), "type": "agent_reference"}})
        telemetry.histogram("sh.agent.duration_ms", (time.time() - t0) * 1000, agent="foundry_billing")
        return r.output_text
    except Exception:
        telemetry.counter("sh.llm.errors", code="foundry")
        return None
