# syntax=docker/dockerfile:1.7
# agent: LangGraph workflows, Google ADK agents (A2A), MCP tool server, invoice monitor.
# Image: ai-invoice-auditor/agent:<version>     Container port: 8000
#
# Layers are ordered by how often they change:
#   OS packages (rarely) -> Python dependencies (sometimes) -> application code (often)
# so editing source code rebuilds only the last, small layers.

# ---- builder: Python dependencies into an isolated virtualenv ---------------------------
FROM python:3.11.14-slim-bookworm AS builder
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
 && pip uninstall -y pip setuptools wheel \
 && find /opt/venv -type d -name "__pycache__" -prune -exec rm -rf {} +

# ---- runtime ------------------------------------------------------------------------------
FROM python:3.11.14-slim-bookworm AS runtime
LABEL org.opencontainers.image.title="ai-invoice-auditor-agent" \
      org.opencontainers.image.description="Agentic invoice auditing: extraction, translation, validation, reporting, RAG" \
      org.opencontainers.image.source="https://github.com/your-org/ai-invoice-auditor"

# OCR and PDF rendering. Language packs match the dataset: English, Spanish, German, French.
# The apt cache is removed in the same layer that creates it.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-eng tesseract-ocr-spa tesseract-ocr-deu tesseract-ocr-fra \
      poppler-utils \
 && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    HOME=/home/app \
    LITELLM_LOCAL_MODEL_COST_MAP=True \
    CONFIG_DIR=/app/configs

RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --create-home --home-dir /home/app --shell /usr/sbin/nologin app \
 && mkdir -p /data/incoming /data/files/archive /data/files/reports \
 && chown -R app:app /data

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
# Configuration (rules, personas, prompts) is also mounted read-only by compose so it can be
# tuned without a rebuild; the copy here makes the image runnable on its own.
COPY --chown=app:app configs ./configs
COPY --chown=app:app invoice_auditor ./invoice_auditor

USER app
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"]

# Long-lived foreground server; JSON logs go to stdout.
CMD ["uvicorn", "invoice_auditor.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--timeout-graceful-shutdown", "20"]
