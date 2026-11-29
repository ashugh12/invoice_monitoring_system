"""Calls to the agent service (by compose service name). All writes go through here."""

from typing import Any

import httpx

from dashboard.settings import get_settings


class AgentError(RuntimeError):
    pass


def _request(method: str, path: str, **kwargs: Any) -> Any:
    settings = get_settings()
    headers = {"X-API-Key": settings.agent_api_token.get_secret_value()} if settings.agent_api_token else {}
    try:
        response = httpx.request(method, f"{settings.agent_url.rstrip('/')}{path}", headers=headers,
                                 timeout=settings.request_timeout_seconds, **kwargs)
    except httpx.HTTPError as exc:
        raise AgentError(f"The audit service could not be reached ({type(exc).__name__}). Try again in a moment.") from exc
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise AgentError(str(detail))
    return response.json()


def health() -> dict[str, Any]:
    settings = get_settings()
    try:
        return httpx.get(f"{settings.agent_url.rstrip('/')}/health", timeout=5).json()
    except (httpx.HTTPError, ValueError):
        return {"status": "unreachable"}


def agents() -> dict[str, Any]:
    return _request("GET", "/agents")


def tools() -> dict[str, Any]:
    return _request("GET", "/tools")


def index_status() -> dict[str, Any]:
    return _request("GET", "/rag/index")


def ask(question: str, invoice_ids: list[str] | None, session_id: str) -> dict[str, Any]:
    return _request("POST", "/rag/query", json={"question": question, "invoice_ids": invoice_ids,
                                                "session_id": session_id})


def decide(invoice_id: str, decision: str, reviewer: str, comment: str | None) -> dict[str, Any]:
    return _request("POST", f"/invoices/{invoice_id}/review",
                    json={"decision": decision, "reviewer": reviewer, "comment": comment or None})


def correct(invoice_id: str, corrections: list[dict[str, str | None]], corrected_by: str,
            comment: str | None) -> dict[str, Any]:
    return _request("POST", f"/invoices/{invoice_id}/corrections",
                    json={"corrections": corrections, "corrected_by": corrected_by, "comment": comment or None})


def retry(invoice_id: str) -> dict[str, Any]:
    return _request("POST", f"/invoices/{invoice_id}/retry")


def upload(name: str, content: bytes) -> dict[str, Any]:
    return _request("POST", "/invoices/upload", files={"file": (name, content)})


def reindex() -> dict[str, Any]:
    return _request("POST", "/rag/reindex")
