#!/usr/bin/env bash
# Action group + alert rules of spec 7.7 (metric, KQL and availability alerts). Review thresholds before use.
set -euo pipefail
RG=${RG:-rg-smarthospital-dev}; EMAIL=${ONCALL_EMAIL:?set ONCALL_EMAIL}
az monitor action-group create -g $RG -n ag-smarthospital --short-name shalerts --action email oncall "$EMAIL"
AI=$(az monitor app-insights component show -g $RG -a appi-smarthospital --query id -o tsv)
LAW=$(az monitor log-analytics workspace show -g $RG -n law-smarthospital --query id -o tsv)
kql() { # name severity query description
  az monitor scheduled-query create -g $RG -n "$1" --scopes $LAW --severity $2 --evaluation-frequency 5m --window-size 10m \
    --condition "count 'Q' > 0" --condition-query Q="$3" --action-groups ag-smarthospital --description "$4"; }
kql high-failure-rate 2 "AppRequests | where TimeGenerated>ago(5m) | summarize t=count(), f=countif(Success==false) by AppRoleName | where t>20 and todouble(f)/t>0.05" "Failed requests above 5 percent"
kql booking-latency 3 "AppRequests | where TimeGenerated>ago(10m) and Name has 'POST /v1/appointments' | summarize p=percentile(DurationMs,95) | where p>800" "Booking p95 above 800 ms"
kql container-restarts 2 "ContainerAppSystemLogs_CL | where TimeGenerated>ago(15m) and Reason_s has 'restart' | summarize n=count() by ContainerAppName_s | where n>3" "More than 3 restarts in 15 minutes"
kql suspicious-access 2 "AppTraces | where TimeGenerated>ago(5m) and Message has 'access.denied' | summarize n=count() by tostring(Properties.user_role) | where n>10" "More than 10 forbidden accesses"
kql guardrail-spike 3 "AppMetrics | where Name=='sh.agent.guardrail_blocks' and TimeGenerated>ago(1d) | summarize d=sum(Sum)" "Guardrail blocks above baseline"
kql llm-throttling 3 "AppMetrics | where Name=='sh.llm.errors' and TimeGenerated>ago(10m) | summarize e=sum(Sum) | where e>0" "Model errors / 429"
kql critical-lab-late 1 "AppMetrics | where Name=='sh.lab.critical_alerts' and tostring(Properties.status)=='late' and TimeGenerated>ago(10m) | summarize n=sum(Sum) | where n>0" "Critical lab value not acknowledged in time"
az monitor metrics alert create -g $RG -n dead-letter --scopes $(az servicebus namespace show -g $RG -n ${SB:?set SB namespace name} --query id -o tsv) --condition "max DeadletteredMessages > 0" --window-size 5m --evaluation-frequency 1m --severity 2 --action ag-smarthospital
az monitor metrics alert create -g $RG -n event-backlog --scopes $(az servicebus namespace show -g $RG -n $SB --query id -o tsv) --condition "max ActiveMessages > 50" --window-size 5m --evaluation-frequency 1m --severity 2 --action ag-smarthospital
az monitor metrics alert create -g $RG -n alert-restarts --scopes $(az containerapp show -g $RG -n appointment --query id -o tsv) --condition "total RestartCount > 3" --window-size 15m --evaluation-frequency 5m --severity 2 --action ag-smarthospital
az monitor app-insights web-test create -g $RG -n gateway-health --defined-web-test-name gateway-health --location "Central India" --kind ping --web-test-kind ping --synthetic-monitor-id gateway-health --frequency 300 --timeout 30 --enabled true --locations Id="apac-in-pnq-edge" Id="apac-sg-sin-azr" --tags "hidden-link:$AI=Resource" --xml-definition "<WebTest xmlns='http://microsoft.com/schemas/VisualStudio/TeamTest/2010' Name='gateway-health' Enabled='True' Timeout='30'><Items><Request Url='https://GATEWAY_FQDN/gateway/health' /></Items></WebTest>"   # replace GATEWAY_FQDN
echo "Budget alert: az consumption budget create (80 and 100 percent of the monthly budget); set daily token budgets with MAX_TOKENS_PER_REQUEST / DAILY_TOKEN_BUDGET."
