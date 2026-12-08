FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
WORKDIR /app
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements/runtime.txt /tmp/runtime.txt
RUN python -m pip install --no-cache-dir -r /tmp/runtime.txt && rm /tmp/runtime.txt
COPY src/ /app/src/
RUN install -d -m 0755 /app/reports
COPY --chmod=0444 reports/phase3-development.json /app/reports/phase3-development.json
USER 1000:1000
CMD ["python", "-m", "uvicorn", "agentguard.api:app", "--host", "127.0.0.1", "--port", "18000", "--workers", "1", "--no-access-log", "--no-proxy-headers", "--limit-concurrency", "32", "--timeout-graceful-shutdown", "20"]
