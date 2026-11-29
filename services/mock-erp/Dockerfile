# syntax=docker/dockerfile:1.7
# mock-erp: FastAPI service serving vendor, PO and SKU master data from PostgreSQL.
# Image: ai-invoice-auditor/mock-erp:<version>     Container port: 8000

# ---- builder: resolve Python dependencies into an isolated virtualenv ----------------
FROM python:3.11.14-slim-bookworm AS builder
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
# Copied on its own so that editing source code does not invalidate this layer.
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# ---- runtime -----------------------------------------------------------------------
FROM python:3.11.14-slim-bookworm AS runtime
LABEL org.opencontainers.image.title="ai-invoice-auditor-mock-erp" \
      org.opencontainers.image.description="Mock ERP API (vendors, purchase orders, SKUs)" \
      org.opencontainers.image.source="https://github.com/your-org/ai-invoice-auditor"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH

RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --create-home --home-dir /home/app --shell /usr/sbin/nologin app

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --chown=app:app mock_erp ./mock_erp

USER app
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=5 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"]

# Long-lived foreground server; logs go to stdout/stderr.
CMD ["uvicorn", "mock_erp.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
