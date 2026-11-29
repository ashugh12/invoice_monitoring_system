"""Shared FastAPI dependencies."""

import hmac

from fastapi import Header, HTTPException, Request, status

from invoice_auditor.container import Container, get_container
from invoice_auditor.graph.runner import WorkflowRunner


def container() -> Container:
    return get_container()


def runner(request: Request) -> WorkflowRunner:
    workflow = getattr(request.app.state, "runner", None)
    if workflow is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "agent is starting")
    return workflow


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Write operations require the shared API key when AGENT_API_TOKEN is configured."""
    expected = get_container().settings.agent_api_token
    if expected is None:
        return
    if not x_api_key or not hmac.compare_digest(x_api_key, expected.get_secret_value()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing or invalid X-API-Key")
