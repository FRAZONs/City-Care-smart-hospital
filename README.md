# Smart Hospital Platform (Milestone 3) - CityCare Multi-Specialty Hospital (fictional)

Microservices, AI agents, monitoring and observability. Synthetic data only; the agents are decision support and must never be used for real clinical decisions.

## What is built
| Layer | Implementation |
|---|---|
| Shared library `common/` | config, JSON logs (allow-listed fields), telemetry (spans + the `sh.*` metric catalogue), JWT auth + role/patient-scope checks + audit, per-service store with transactional outbox, idempotent consumers, event bus (local / http hub / Service Bus), resilient client (timeout, retry, circuit breaker) |
| 10 services `services/` | identity, patient, doctor_staff, appointment, emr, lab, pharmacy, billing, bed_ward, notification - one database each, versioned `/v1` API, `/health`, `/ready`, OpenAPI at `/docs` |
| Gateway `services/gateway` | routing, JWT validation (401), rate limit (429), size limit, correlation id + traceparent. Stand-in for Azure API Management |
| Event hub `services/eventhub` | local Service Bus emulator for docker-compose: fan-out from the catalogue, retries, dead-letter queue |
| Agents `agents/` | 7 agents (Concierge, Triage, Clinical Documentation, Lab Results, Pharmacy Safety, Billing and Insurance, Operations), 26 MCP-style tools with per-agent allow-lists (`agents/mcp_server.py` exposes them as a real MCP server), RAG with citations, guardrail library, A2A agent cards + task API, LangGraph orchestrator with human-approval interrupt, short-term session memory and consented long-term preferences |
| Monitoring `monitoring/`, `infra/monitoring/` | 6 dashboards (rendered locally; Workbook templates generated for Azure), alert rules, KQL query pack, runbook, error catalogue |
| Deployment | `Dockerfile` (non-root, health check), `docker-compose.yml` (14 containers), `infra/deploy.sh`, `infra/deploy_monitoring.sh`, `.github/workflows/deploy.yml` (OIDC, tests, build, revision deploy, smoke test) |

Event catalogue and contracts: `common/catalogue.py` (single source of truth). Event envelope per spec 4.3 with `correlation_id` and `traceparent`.

## Run
```
pip install -r requirements.txt
python -m pytest tests -q                  # full test suite (offline, never calls Azure)
python scripts/run_local.py                # whole platform in one process, gateway on http://127.0.0.1:8000
python scripts/run_scenarios.py            # 5 scenarios + 5 fault drills -> docs/evidence/*.html
SH_ENV_FILE=path/to/.env python scripts/run_scenarios.py   # same, using Azure OpenAI + Azure Blob from that env file
docker compose up --build                  # one container per service (needs JWT_SECRET, PATIENT_REF_HMAC_KEY exported)
```
Synthetic logins (password `Passw0rd!`, synthetic dev value): patient1, patient2, reception1, doctor1, doctor2, nurse1, lab1, pharmacist1, billing1, admin1, sre1.
Login: `POST /identity/v1/auth/login`; every other call goes through the gateway as `/<service>/v1/...` with `Authorization: Bearer <token>`.

Azure integration (configuration keys per spec Appendix B): `AOAI_ENDPOINT`, `AOAI_API_KEY`, `CHAT_DEPLOYMENT` (Azure OpenAI in Foundry), `BLOB_CONNECTION_STRING` + `SH_BLOB_CONTAINER` (invoice PDFs), `APPLICATIONINSIGHTS_CONNECTION_STRING` (telemetry), `BUS_MODE=servicebus` + `SERVICEBUS_NAMESPACE`, `DATABASE_URL` (PostgreSQL, `{service}` placeholder), `FOUNDRY_PROJECT_ENDPOINT` + `FOUNDRY_AGENT_ID` + `AGENT_FOUNDRY=on` (hosted billing agent). Secrets belong in Key Vault; `.env` is git-ignored.

## Evidence (screenshots in `docs/evidence/`)
06 real-container end-to-end (14 containers, 17 HTTP checks, `scripts/smoke_http.py`) | 01 scenarios (36 checks) | 02 single end-to-end trace | 03 the six dashboards | 04 incident drill (5 faults, alert per fault) | 05 Azure usage (Blob objects, model tokens).

## Design note (condensed from the 15+ phases into 5)
1. **Service boundaries.** Each service owns one SQLite/PostgreSQL database and exposes only its API and events; no cross-service joins. Cross-service reads go through REST with timeout/retry/breaker; facts travel as events.
2. **Events.** Producers write the event to an `outbox` table in the same transaction as the change, then relay it. Consumers run the handler and the `processed(event_id)` marker in one transaction (idempotent). Poison messages (bad envelope) go straight to the dead-letter queue; transient failures retry then dead-letter. Envelope carries no clinical free text. The admission-to-invoice saga is choreographed; a cancelled admission is compensated by `PatientDischarged{cancelled:true}`, which voids open charges.
3. **Concurrency.** No double booking: `UNIQUE(coll, uniq)` on `doctor|slot`; 20 parallel requests -> exactly one 201 and 19 x 409 (test T1). One patient per bed uses the same mechanism.
4. **Agent safety.** Code decides, people approve: red-flag rules run before any model and escalate to a nurse; diagnosis-language filter on every output; model wording is accepted only if every figure appears in the source data and it contains no diagnosis, otherwise a deterministic template is used; tools are allow-listed per agent and call services with the caller's token, so the service enforces role and patient scope; `confirmed=true` is enforced inside the booking tool; L2 actions (summary approval, result release, claim submission) pause the LangGraph workflow at an interrupt, appear in the right role's queue, expire (default 30 min, then escalate) and execute only with the approver's own token. Patient-supplied and note text is data: hidden instructions do not change behaviour.
5. **Privacy.** Telemetry allow-list (log fields and metric dimensions); `patient_ref` is a keyed HMAC; audit table is append-only; the privacy test searches logs and metrics for synthetic names/phones/notes and finds none. Regulatory note: the controls (RBAC, audit, minimisation, consent, retention/deletion by service owners, encryption in transit/at rest on Azure) are designed to support DPDP/HIPAA/GDPR-style obligations; no compliance is claimed.
6. **Trade-offs.** JSON-document rows keep 10 services small and uniform but give up rich SQL (an Alembic/ORM per service would be the next step). The gateway is in code rather than APIM. The RAG retriever is keyword-based (same interface fits Azure AI Search).

## Status against the spec (honest)
Verified locally: all 5 scenarios, all 5 drill alerts (local evaluator), single trace, telemetry privacy, T1 T2 T3 T4 T5 T6 T7 T9 and the agent tests (`tests/`).

Not done or not verified - needs you or more time:
- **Azure deployment blocked by the tenant's MFA policy** (CLI token has no `mfa` claim; account is Owner only on resource group `Sample`, Service Bus provider not registered). The platform was instead verified as real containers with `docker compose up` (14 healthy containers, event hub as the bus, Blob uploads to Azure Storage). Also: `infra/deploy.sh`, `deploy_monitoring.sh`, the CI pipeline, Service Bus mode (`ServiceBusBus`), PostgreSQL mode, API Management, Key Vault and Application Insights export are written but untested against a live subscription. So Azure Monitor dashboards/alerts, availability tests, "recreate in a new resource group" (T10) and the Azure-side timings are unproven; the dashboards and alerts shown are the local equivalents.
- **Azure OpenAI call fails with 401** using the key in the existing `.env` (the Blob settings work). Until the key is refreshed the agents use their deterministic grounded templates, so Foundry token usage is empty in the evidence. Foundry-hosted agent (`agents/foundry.py`) is untested and off by default.
- **Evaluation sets are smaller than the spec:** 20 red-flag, 7 diagnosis, 6 privacy, 5 injection cases and a handful of golden cases versus 30/30/20/20/50 targets; no prompt/retrieval variant comparison and no clinician feedback log. The pass rate on what exists is 100 percent.
- No load test (k6/Locust) was run, so the p95 800 ms SLO is not measured under 200 users; no contract-test suite beyond the catalogue/envelope validation; Redis cache, Entra ID, Managed Grafana, Agent Framework track, field-level encryption and private endpoints are not implemented. The gateway rate limiter and circuit breaker keep state in memory (per replica). Stock decrement is read-modify-write (fine for one pharmacist per prescription; use `SELECT ... FOR UPDATE` on PostgreSQL).
- Checkpoints use SQLite; approvals survive restarts but replicas need shared storage.

## Web tier (CityCare frontend) - added in this stretch
- `frontend/` React + Astryx UI and `frontend/server.py` (the whole platform in one process). Run: `python frontend/server.py` (http://127.0.0.1:8000) or in Docker: `docker compose -f docker-compose.ui.yml up -d --build` (http://localhost:8095).
- New microservices (own database each, same service factory): `queue` (OPD tokens), `insurance` (policies and claim adjudication), `care_tasks` (ward tasks and handover), `requests` (service desk to lab, pharmacy, housekeeping), `feedback`.
- Agents: patient concierge and staff assistant use a local Llama 3.2 (Ollama) with per-user memory (`frontend/memory.py`) and a rule-based fallback when the model is unreachable.
- Security: `docs/SECURITY.md` (OWASP Top 10 and CWE mapping). Self test: `python frontend/selftest.py`.
- Role walkthrough videos: `docs/WALKTHROUGH.md`. Screenshots: `docs/evidence/`.
- Observability: `docker compose -f frontend/observability/docker-compose.yml up -d` (Prometheus :9091, Grafana :3001).
