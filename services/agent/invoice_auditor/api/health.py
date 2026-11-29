"""Health, metrics and the agent/tool registry."""

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from invoice_auditor import __version__
from invoice_auditor.api.dependencies import container
from invoice_auditor.container import Container
from invoice_auditor.infrastructure.model_server import server_status
from invoice_auditor.observability import tracing

router = APIRouter(tags=["operations"])


def _check(fn) -> str:
    try:
        return "ok" if fn() else "unreachable"
    except Exception:
        return "unreachable"


@router.get("/health")
def health(request: Request, c: Container = Depends(container)) -> JSONResponse:
    def postgres() -> bool:
        with c.app_pool.connection() as conn:
            conn.execute("SELECT 1")
        return True

    checks = {
        "postgres": _check(postgres),
        "qdrant": _check(c.vectors.ping),
        "mock_erp": _check(c.erp.health),
        "redis": "ok" if c.cache.ping() else "degraded",  # cache only: slower, not broken
    }
    # The model server is reported but not required for health: if it disappears at run time
    # the gateway falls back and invoices are routed to human review instead of failing.
    llm = {"ollama": lambda: server_status(c.settings.llm_api_base), "bedrock": lambda: "configured",
           "mock": lambda: "offline fallbacks"}[c.settings.llm_mode]()
    ready = getattr(request.app.state, "ready", False)
    healthy = ready and all(v == "ok" for k, v in checks.items() if k != "redis")
    body = {
        "status": "ok" if healthy else "unavailable",
        "version": __version__,
        "llm_mode": c.settings.llm_mode,
        "llm": {"status": llm, "generation_model": c.settings.model_rag, "embedding_model": c.embeddings.model},
        "tracing": "langfuse" if tracing.is_enabled() else "disabled",
        "dependencies": checks,
        "mcp_tools": len(getattr(request.app.state, "tools", [])),
        "a2a_agents": [a.key for a in getattr(request.app.state, "a2a_apps", [])],
        "monitor": "running" if getattr(request.app.state, "monitor", None) else "disabled",
    }
    return JSONResponse(body, status_code=200 if healthy else 503)


@router.get("/metrics")
def prometheus_metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@router.get("/agents")
def agents(request: Request, c: Container = Depends(container)) -> dict[str, Any]:
    base = c.settings.public_base_url.rstrip("/")
    registry = []
    for name, spec in c.config.agents.items():
        entry = {"name": name, **spec}
        if spec.get("transport") == "a2a":
            key = name.replace("_agent", "")
            entry["agent_card"] = f"{base}/a2a/{key}/.well-known/agent-card.json"
        registry.append(entry)
    return {"agents": registry}


@router.get("/tools")
def tools(request: Request) -> dict[str, Any]:
    return {"server": "invoice-auditor-tools", "transport": ["in-process", "streamable-http:/mcp"],
            "tools": getattr(request.app.state, "tools", [])}
