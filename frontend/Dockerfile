# CityCare web tier: React frontend + the whole platform (gateway, services, agents, orchestrator) in one container.
#   docker compose -f docker-compose.ui.yml up -d --build      ->  http://localhost:8095
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm install --legacy-peer-deps --no-audit --no-fund
COPY frontend/ ./
RUN npx vite build

FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data HOST=0.0.0.0 PORT=8000
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -r -u 10001 app && mkdir /data && chown app /data
COPY common common
COPY services services
COPY agents agents
COPY data data
COPY scripts scripts
COPY monitoring monitoring
COPY events events
COPY frontend/server.py frontend/llm_concierge.py frontend/staff_agent.py frontend/memory.py frontend/guard.py frontend/security.py frontend/
COPY --from=web /web/dist frontend/dist
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=4s --start-period=60s CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/')"
CMD ["python", "frontend/server.py"]
