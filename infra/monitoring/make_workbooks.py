"""Generates the six Azure Workbook templates (gallery JSON) from monitoring/queries/dashboards.kql.
Import in Azure Monitor > Workbooks > New > Advanced editor, or deploy via Bicep/ARM `microsoft.insights/workbooks`."""
import json, os
D = {
 "1-platform-health": [("Failures and p95 per service", "AppRequests | summarize total=count(), failed=countif(Success==false), p95=percentile(DurationMs,95) by AppRoleName, bin(TimeGenerated, 15m) | render timechart"),
                       ("Restarts and replicas", "ContainerAppSystemLogs_CL | where Reason_s has 'restart' | summarize n=count() by ContainerAppName_s, bin(TimeGenerated,15m)"),
                       ("SLO: gateway availability", "AppRequests | where AppRoleName=='gateway' | summarize avail=1.0-todouble(countif(Success==false))/count()")],
 "2-api-dependency-performance": [("Top slow operations", "AppRequests | summarize p95=percentile(DurationMs,95), calls=count() by AppRoleName, Name | top 15 by p95 desc"),
                                  ("Error codes by operation", "AppTraces | where Properties.error_code != '' | summarize n=count() by tostring(Properties.error_code), AppRoleName"),
                                  ("Dependency failures", "AppDependencies | where Success==false | summarize n=count() by Target, Name")],
 "3-clinical-operations": [("Appointments by channel", "AppMetrics | where Name=='sh.appointments.booked' | summarize n=sum(Sum) by tostring(Properties.channel), bin(TimeGenerated,1h)"),
                           ("OPD wait and lab turnaround", "AppMetrics | where Name in ('sh.opd.wait_ms','sh.lab.turnaround_ms') | summarize avg(Sum/Count) by Name, bin(TimeGenerated,1h)"),
                           ("Critical alerts by status", "AppMetrics | where Name=='sh.lab.critical_alerts' | summarize n=sum(Sum) by tostring(Properties.status)"),
                           ("Bed occupancy", "AppMetrics | where Name=='sh.beds.occupancy_ratio' | summarize max(Max) by tostring(Properties.ward), bin(TimeGenerated,1h)")],
 "4-messaging-workflow": [("Active and dead-letter messages", "AzureMetrics | where ResourceProvider=='MICROSOFT.SERVICEBUS' and MetricName in ('ActiveMessages','DeadletteredMessages') | summarize max(Maximum) by MetricName, bin(TimeGenerated,5m)"),
                          ("Published vs consumed", "AppMetrics | where Name in ('sh.events.published','sh.events.consumed') | summarize n=sum(Sum) by Name, tostring(Properties.event_type)"),
                          ("Event latency p95", "AppMetrics | where Name=='sh.events.latency_ms' | summarize avg(Sum/Count) by tostring(Properties.event_type)")],
 "5-agents-llm": [("Runs by agent and status", "AppMetrics | where Name=='sh.agent.runs' | summarize n=sum(Sum) by tostring(Properties.agent), tostring(Properties.status), bin(TimeGenerated,1h)"),
                  ("Guardrail blocks by rule", "AppMetrics | where Name=='sh.agent.guardrail_blocks' | summarize n=sum(Sum) by tostring(Properties.rule)"),
                  ("Approvals and wait", "AppMetrics | where Name in ('sh.agent.approvals','sh.agent.approval_wait_ms') | summarize n=sum(Sum) by Name, tostring(Properties.outcome)"),
                  ("Tokens and cost driver", "AppMetrics | where Name=='sh.llm.tokens' | summarize tokens=sum(Sum) by tostring(Properties.agent), bin(TimeGenerated,1d)"),
                  ("LLM errors / 429", "AppMetrics | where Name=='sh.llm.errors' | summarize n=sum(Sum) by tostring(Properties.code)")],
 "6-security-audit": [("Failed logins and token errors", "AppMetrics | where Name=='sh.auth.failures' | summarize n=sum(Sum) by tostring(Properties.reason), bin(TimeGenerated,15m)"),
                      ("403 by role and service", "AppTraces | where Message has 'access.denied' | summarize n=count() by tostring(Properties.user_role), AppRoleName"),
                      ("Audit events (restricted data)", "AppTraces | where Properties.audit == 'true' | summarize n=count() by Message | top 15 by n desc"),
                      ("After-hours access", "AppTraces | where Properties.audit == 'true' and (hourofday(TimeGenerated) < 6 or hourofday(TimeGenerated) > 22) | summarize n=count() by tostring(Properties.user_role)")]}
os.makedirs(os.path.join(os.path.dirname(__file__), "workbooks"), exist_ok=True)
for name, panels in D.items():
    items = [{"type": 9, "name": "params", "content": {"version": "KqlParameterItem/1.0", "parameters": [{"id": "tr", "version": "KqlParameterItem/1.0", "name": "TimeRange", "type": 4, "value": {"durationMs": 86400000}}]}}]
    items += [{"type": 3, "name": f"q{i}", "content": {"version": "KqlItem/1.0", "title": t, "query": q, "size": 0, "timeContext": {"durationMs": 86400000}, "timeContextFromParameter": "TimeRange", "queryType": 0, "resourceType": "microsoft.operationalinsights/workspaces"}} for i, (t, q) in enumerate(panels)]
    json.dump({"version": "Notebook/1.0", "items": items, "$schema": "https://github.com/Microsoft/Application-Insights-Workbooks/blob/master/schema/workbook.json"}, open(os.path.join(os.path.dirname(__file__), "workbooks", name + ".workbook.json"), "w"), indent=1)
with open(os.path.join(os.path.dirname(__file__), "..", "..", "monitoring", "queries", "dashboards.kql"), "w") as f:
    for name, panels in D.items():
        f.write(f"// ===== {name} =====\n" + "\n\n".join(f"// {t}\n{q}" for t, q in panels) + "\n\n")
