# Runbook (spec 7.11)

Every alert in `monitoring/alerts.py` / `infra/deploy_monitoring.sh` maps to a row here. Alerts reach the action group `ag-smarthospital` (email, plus a Teams webhook if configured).

| Alert | Meaning | Confirm | Mitigate | Escalate |
|---|---|---|---|---|
| Service down / High failure rate | A service returns 5xx or has no healthy replica | Dashboard 1, Application map: which service and exception; was there a deployment? | Roll back to the previous revision (`az containerapp revision activate`); restart; scale up | Service owner |
| Booking latency | p95 of POST /v1/appointments above 800 ms for 10 min | Dashboard 2 top slow operations; `db.query` spans in a slow trace; database CPU/connections | Remove the slow query or scale the database; compare before/after | Service owner |
| Dead-letter messages | An event could not be processed after the max delivery count | Dashboard 4; inspect the message and error code: one poison message or a broken consumer? | Fix the consumer or data, then replay from the DLQ (`POST /dlq/replay` on the hub, or resubmit from Service Bus Explorer) | Service owner |
| Event backlog | Oldest message age above 2 min on a critical topic | Queue depth and consumer replicas; slow database? | Scale consumers; fix the slow query; pause producers temporarily if needed | Platform owner |
| Critical lab alert late | CriticalLabValueDetected not acknowledged in time | Trace the event Lab -> Notification -> doctor | Re-send manually; call the doctor; fix the failing hop | Clinical lead and service owner |
| Container instability | More than 3 restarts in 15 min | Container Apps system logs, OOM, bad config (CONFIG_ERROR) | Roll back; raise memory; fix configuration | Service owner |
| LLM throttling / failures | 429 or model errors | `sh.llm.errors` by code; quota; deployment name | Reduce parallelism, raise capacity, agents already fall back to grounded templates | Platform owner |
| Guardrail spike | Guardrail blocks above baseline | Dashboard 5 by rule: injection campaign or a prompt regression? | Review blocked inputs (no content is logged; use correlation ids); tighten rules | AI lead / security |
| Suspicious access | More than 10 denied accesses in 5 min, or after-hours access | Dashboard 6: who (role), which service, which records | Disable the account or token; review the audit log; inform the security contact | Security contact |
| Token or cost budget | Daily tokens/cost above budget | Dashboard 5 tokens per agent per day | Lower max tokens, cache, switch model size | Platform owner |

## Incident drill (five fault injections)
`python scripts/run_scenarios.py` performs all five locally and writes `docs/evidence/04_incident_drill.html`. In Azure repeat them against the deployed platform and record the alert timestamps: (1) stop the Lab container app, (2) lower the Appointment database capacity or add a long-running query, (3) set a wrong `CHAT_DEPLOYMENT`, (4) send 20 requests with an expired token, (5) publish a malformed event. Record time to detect, diagnose and recover for each, with screenshots of the alert, dashboard and trace.

## Post-incident review template
Timeline | Root cause | What monitoring caught | What it missed | Improvements (owner, date).
