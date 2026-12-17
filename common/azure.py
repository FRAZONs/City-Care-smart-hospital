"""Azure integrations: Azure OpenAI in Foundry (chat) and Azure Blob Storage (documents).
Configuration comes from the environment; SH_ENV_FILE may point at an existing .env which is loaded in-process
(values are never printed or logged). Everything degrades gracefully when Azure is not configured (tests, offline)."""
import os, time
from common import telemetry
from common.config import env
from common.errors import AppError
from common.logging import log

_loaded = False


def load_env_file():
    global _loaded
    path = env("SH_ENV_FILE") or (".env" if os.path.exists(".env") else None)
    if _loaded or not path or not os.path.exists(path):
        return
    _loaded = True
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def llm_enabled() -> bool:
    load_env_file()
    return env("AGENT_LLM", "on") != "off" and bool(env("AOAI_ENDPOINT") and env("AOAI_API_KEY") and env("CHAT_DEPLOYMENT"))


def chat(system: str, user: str, agent: str, max_tokens: int = 1200) -> str | None:
    """One Azure OpenAI chat call. Returns None when disabled; raises AppError(LLM_*) on failure.
    Only references / ids / figures are ever put in `user` (callers minimise and mask). Prompt text is never logged."""
    if not llm_enabled():
        return None
    from openai import AzureOpenAI, RateLimitError, APITimeoutError
    dep = env("CHAT_DEPLOYMENT")
    t0 = time.time()
    try:
        with telemetry.span("llm.call", deployment=dep, agent=agent):
            ep = env("AOAI_ENDPOINT").rstrip("/")
            if ep.endswith("/openai/v1"):   # Azure OpenAI "v1" endpoint: standard client with base_url
                from openai import OpenAI
                c = OpenAI(base_url=ep + "/", api_key=env("AOAI_API_KEY"), max_retries=2, timeout=60)
            else:
                c = AzureOpenAI(azure_endpoint=ep, api_key=env("AOAI_API_KEY"),
                                api_version=env("AOAI_API_VERSION", "2025-04-01-preview"), max_retries=2, timeout=60)
            r = c.chat.completions.create(model=dep, messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                                          max_completion_tokens=max_tokens)
        u = r.usage
        telemetry.counter("sh.llm.tokens", u.prompt_tokens, deployment=dep, kind="prompt", agent=agent)
        telemetry.counter("sh.llm.tokens", u.completion_tokens, deployment=dep, kind="completion", agent=agent)
        return (r.choices[0].message.content or "").strip() or None
    except RateLimitError:
        telemetry.counter("sh.llm.errors", code="429"); raise AppError("LLM_RATE_LIMIT", "model throttled")
    except APITimeoutError:
        telemetry.counter("sh.llm.errors", code="timeout"); raise AppError("LLM_TIMEOUT", "model timeout")
    except Exception as e:
        telemetry.counter("sh.llm.errors", code="other")
        log("llm.failed", "ERROR", error_code="LLM_TIMEOUT", exception=type(e).__name__)
        raise AppError("LLM_TIMEOUT", "model unavailable")


def blob_put(name: str, data: bytes, content_type: str = "application/octet-stream") -> str | None:
    """Store a document in Azure Blob (container SH_BLOB_CONTAINER, default 'smarthospital'). None if not configured."""
    load_env_file()
    cs = env("BLOB_CONNECTION_STRING")
    if not cs or env("SH_BLOB", "on") == "off":
        return None
    try:
        from azure.storage.blob import BlobServiceClient, ContentSettings
        svc = BlobServiceClient.from_connection_string(cs)
        cont = svc.get_container_client(env("SH_BLOB_CONTAINER", "smarthospital"))
        if not cont.exists():
            cont.create_container()
        cont.upload_blob(name, data, overwrite=True, content_settings=ContentSettings(content_type=content_type))
        return f"{cont.url}/{name}"
    except Exception as e:
        log("blob.failed", "ERROR", error_code="DEP_UNAVAILABLE", exception=type(e).__name__)
        return None
