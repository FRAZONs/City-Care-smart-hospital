#!/usr/bin/env bash
# Smart Hospital Platform - Azure deployment into an EXISTING resource group (Owner on the RG is enough).
#   bash infra/deploy.sh infra     # ACR, Log Analytics, App Insights, Container Apps env, identity, PostgreSQL + 13 databases
#   bash infra/deploy.sh image     # build the single image in ACR
#   bash infra/deploy.sh apps      # 14 container apps (gateway is the only external ingress)
#   bash infra/deploy.sh delete    # remove only the resources created here (prefix shosp)
# Event transport: the event hub container (Service Bus emulator) because Microsoft.ServiceBus was not registered for this
# subscription; common/events.py already contains a ServiceBus backend (BUS_MODE=servicebus) for when it is available.
set -euo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."
RG=${RG:-Sample}; LOC=${LOC:-westus2}; SUF=${SUF:-arh}
ACR=acrshosp$SUF; LAW=law-shosp; AI=appi-shosp; CAE=cae-shosp; ID=id-shosp; PG=pg-shosp-$SUF; TAG=${TAG:-v1}
STATE=infra/.deploy.env
DBS="identity patient doctor_staff appointment emr lab pharmacy billing bed_ward notification agents orchestrator gateway"
APPS="identity:services.identity.app:create_app patient:services.patient.app:create_app doctor_staff:services.doctor_staff.app:create_app appointment:services.appointment.app:create_app emr:services.emr.app:create_app lab:services.lab.app:create_app pharmacy:services.pharmacy.app:create_app billing:services.billing.app:create_app bed_ward:services.bed_ward.app:create_app notification:services.notification.app:create_app agents:agents.service:create_agents_app orchestrator:agents.service:create_orchestrator_app eventhub:services.eventhub.app:create_app gateway:services.gateway.app:create_app"
envval() { python - "$1" <<'PY'
import sys
for l in open(".env", encoding="utf-8"):
    if l.startswith(sys.argv[1] + "="): print(l.split("=", 1)[1].strip()); break
PY
}
case "${1:-}" in
infra)
  [ -f $STATE ] || echo "PGPASS=$(python -c 'import secrets;print(secrets.token_hex(16))')" > $STATE
  source $STATE
  az acr create -g $RG -n $ACR --sku Basic -l $LOC -o none &
  az monitor log-analytics workspace create -g $RG -n $LAW -l $LOC -o none
  az monitor app-insights component create -g $RG -a $AI -l $LOC --workspace $(az monitor log-analytics workspace show -g $RG -n $LAW --query id -o tsv) -o none &
  az containerapp env create -g $RG -n $CAE -l $LOC --logs-workspace-id $(az monitor log-analytics workspace show -g $RG -n $LAW --query customerId -o tsv) --logs-workspace-key $(az monitor log-analytics workspace get-shared-keys -g $RG -n $LAW --query primarySharedKey -o tsv) -o none &
  az identity create -g $RG -n $ID -l $LOC -o none &
  az postgres flexible-server create -g $RG -n $PG -l $LOC --tier Burstable --sku-name Standard_B1ms --version 16 --storage-size 32 \
     --admin-user shadmin --admin-password "$PGPASS" --public-access 0.0.0.0 --yes -o none &
  wait
  for d in $DBS; do az postgres flexible-server db create -g $RG -s $PG -d $d -o none & done; wait
  PRINC=$(az identity show -g $RG -n $ID --query principalId -o tsv)
  az role assignment create --assignee-object-id $PRINC --assignee-principal-type ServicePrincipal --role AcrPull --scope $(az acr show -n $ACR --query id -o tsv) -o none
  echo "infra ready"
  ;;
image)
  az acr build -r $ACR -t sh:$TAG . 
  ;;
apps)
  source $STATE
  DOM=$(az containerapp env show -g $RG -n $CAE --query properties.defaultDomain -o tsv)
  IDRES=$(az identity show -g $RG -n $ID --query id -o tsv)
  PGHOST=$(az postgres flexible-server show -g $RG -n $PG --query fullyQualifiedDomainName -o tsv)
  AICS=$(az monitor app-insights component show -g $RG -a $AI --query connectionString -o tsv)
  URLS=""; for a in $APPS; do n=${a%%:*}; k=$(echo $n | tr a-z A-Z); URLS="$URLS SVC_${k}_URL=https://$n.internal.$DOM"; done
  for a in $APPS; do (
    n=${a%%:*}; mod=${a#*:}; ing=internal; [ $n = gateway ] && ing=external; max=2; [ $n = orchestrator -o $n = eventhub ] && max=1
    az containerapp create -g $RG -n $n --environment $CAE --image $ACR.azurecr.io/sh:$TAG --registry-server $ACR.azurecr.io \
      --user-assigned $IDRES --registry-identity $IDRES --target-port 8000 --ingress $ing --min-replicas 1 --max-replicas $max --cpu 0.5 --memory 1Gi \
      --secrets "jwt=$(envval JWT_SECRET)" "hmac=$(envval PATIENT_REF_HMAC_KEY)" "dburl=postgresql+psycopg://shadmin:$PGPASS@$PGHOST:5432/{service}?sslmode=require" \
                "aics=$AICS" "aoaikey=$(envval AOAI_API_KEY)" "blobcs=$(envval BLOB_CONNECTION_STRING)" \
      --env-vars APP=$mod SERVICE_NAME=$n BUS_MODE=http EVENTHUB_URL=https://eventhub.internal.$DOM LOG_LEVEL=INFO \
        JWT_SECRET=secretref:jwt PATIENT_REF_HMAC_KEY=secretref:hmac DATABASE_URL=secretref:dburl APPLICATIONINSIGHTS_CONNECTION_STRING=secretref:aics \
        AOAI_ENDPOINT=$(envval AOAI_ENDPOINT) CHAT_DEPLOYMENT=$(envval CHAT_DEPLOYMENT) AOAI_API_KEY=secretref:aoaikey AGENT_LLM=on \
        BLOB_CONNECTION_STRING=secretref:blobcs SH_BLOB_CONTAINER=smarthospital $URLS -o none && echo "deployed $n" ) & done; wait
  echo "gateway: https://$(az containerapp show -g $RG -n gateway --query properties.configuration.ingress.fqdn -o tsv)"
  ;;
delete)
  for a in $APPS; do az containerapp delete -g $RG -n ${a%%:*} --yes -o none & done; wait
  az containerapp env delete -g $RG -n $CAE --yes -o none; az postgres flexible-server delete -g $RG -n $PG --yes -o none
  az acr delete -g $RG -n $ACR --yes -o none; az monitor app-insights component delete -g $RG -a $AI -o none
  az monitor log-analytics workspace delete -g $RG -n $LAW --yes --force -o none; az identity delete -g $RG -n $ID
  ;;
*) echo "usage: deploy.sh infra|image|apps|delete"; exit 1;;
esac
