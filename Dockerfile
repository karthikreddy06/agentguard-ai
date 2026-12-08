FROM python:3.12-alpine3.24@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89
WORKDIR /app
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apk upgrade --no-cache
COPY requirements/runtime.txt /tmp/runtime.txt
RUN python -m pip install --no-cache-dir -r /tmp/runtime.txt && rm /tmp/runtime.txt
COPY src/ /app/src/
COPY LICENSE /app/LICENSE
RUN install -d -m 0755 /app/reports
COPY --chmod=0444 reports/phase3-development.json /app/reports/phase3-development.json
USER 1000:1000
CMD ["python", "-m", "uvicorn", "agentguard.api:app", "--host", "127.0.0.1", "--port", "18000", "--workers", "1", "--no-access-log", "--no-proxy-headers", "--limit-concurrency", "32", "--timeout-graceful-shutdown", "20"]
