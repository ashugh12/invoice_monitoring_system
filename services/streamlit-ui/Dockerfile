# syntax=docker/dockerfile:1.7
# streamlit-ui: human-in-the-loop dashboard. Reads the audit schema (read-only role) and
# calls the agent service by name for every change.
# Image: ai-invoice-auditor/streamlit-ui:<version>     Container port: 8501

FROM python:3.11.14-slim-bookworm AS builder
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
 && pip uninstall -y pip setuptools wheel

FROM python:3.11.14-slim-bookworm AS runtime
LABEL org.opencontainers.image.title="ai-invoice-auditor-streamlit-ui" \
      org.opencontainers.image.description="Auditor dashboard: review, correct, decide and ask questions" \
      org.opencontainers.image.source="https://github.com/your-org/ai-invoice-auditor"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app \
    HOME=/home/app \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --create-home --home-dir /home/app --shell /usr/sbin/nologin app

COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
COPY --chown=app:app .streamlit ./.streamlit
COPY --chown=app:app dashboard ./dashboard

USER app
EXPOSE 8501

HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4).status == 200 else 1)"]

# Preflight fails fast if postgres or the agent is unreachable; exec keeps Streamlit in the foreground as PID 1.
CMD ["sh", "-c", "python -m dashboard.preflight && exec streamlit run dashboard/app.py --server.address=0.0.0.0 --server.port=8501"]
