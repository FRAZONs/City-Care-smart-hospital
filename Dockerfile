# One image recipe for every service: docker build --build-arg APP=services.patient.app:create_app -t sh-patient .
FROM python:3.11-slim
ARG APP=services.gateway.app:create_app
ENV APP=${APP} PYTHONUNBUFFERED=1 DATA_DIR=/data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && useradd -r -u 10001 app && mkdir /data && chown app /data
COPY common common
COPY services services
COPY agents agents
COPY data data
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health')"
CMD uvicorn "$APP" --factory --host 0.0.0.0 --port 8000
