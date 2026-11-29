"""Structured JSON logging to stdout, correlated with the invoice being processed."""

import contextvars
import json
import logging
import sys

invoice_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("invoice_id", default=None)
agent_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("agent", default=None)


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if invoice_id := invoice_id_var.get():
            payload["invoice_id"] = invoice_id
        if agent := agent_var.get():
            payload["agent"] = agent
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str, service: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    logging.basicConfig(level=level.upper(), handlers=[handler], force=True)
    for noisy in ("httpx", "httpcore", "LiteLLM", "litellm", "urllib3", "google_adk", "opentelemetry"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
