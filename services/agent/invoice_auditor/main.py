"""Agent service: FastAPI app hosting the LangGraph workflows, the MCP tool server, the
A2A endpoints of the Google ADK agents and the invoice monitor.

Start-up order (any failure stops the process with a clear log line, so Docker reports the
container as unhealthy instead of it running in a broken state):
  1. logging + Langfuse tracing
  2. dependency container (PostgreSQL, Qdrant, mock-erp must answer; Redis is optional)
  3. MCP server + tool discovery; every agent's tools must exist
  4. LangGraph checkpointer tables + compiled workflows
  5. A2A apps for the ADK agents, MCP over HTTP
  6. background: rebuild the vector index if it is empty, recover interrupted runs, start the monitor
"""

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from invoice_auditor import __version__
from invoice_auditor.a2a_protocol.server import build_a2a_apps
from invoice_auditor.agents.invoice_monitor_agent import InvoiceMonitorAgent
from invoice_auditor.api import health, invoices, rag
from invoice_auditor.container import DependencyError, build_container, set_container
from invoice_auditor.domain.config import ConfigStore
from invoice_auditor.graph.runner import WorkflowRunner
from invoice_auditor.guardrails.pii import PiiMasker
from invoice_auditor.logging_config import configure_logging
from invoice_auditor.mcp_tools.client import ToolClient, set_root_client, validate_registry
from invoice_auditor.mcp_tools.server import build_mcp_server
from invoice_auditor.observability import tracing
from invoice_auditor.settings import get_settings

logger = logging.getLogger("invoice_auditor")


class LazyMount:
    """Placeholder for a sub-application that can only be built once dependencies are up."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.app: ASGIApp | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self.app is None:
            await JSONResponse({"detail": f"{self.name} is starting"}, status_code=503)(scope, receive, send)
            return
        await self.app(scope, receive, send)


MOUNTS = {"translation": LazyMount("a2a translation agent"), "reporting": LazyMount("a2a reporting agent"),
          "mcp": LazyMount("mcp server")}


def _background_startup(app: FastAPI, runner: WorkflowRunner, root_tools: ToolClient) -> None:
    c = runner.c
    try:
        created = c.vectors.ensure_collection()
        if (created or c.vectors.count() == 0) and c.repo.indexable_invoice_ids():
            logger.info("vector index is empty but PostgreSQL has invoices: rebuilding from stored text")
            result = root_tools.call("vector_indexer")
            logger.info("rebuilt index: %s invoices, %s chunks", result["invoices"], result["chunks"])
    except Exception:
        logger.exception("vector index check failed (RAG may be incomplete until POST /rag/reindex)")
    try:
        if recovered := runner.recover():
            logger.info("recovered %s interrupted workflow(s) from checkpoints", recovered)
    except Exception:
        logger.exception("recovery of interrupted workflows failed")
    if c.settings.monitor_enabled:
        monitor = InvoiceMonitorAgent(runner)
        monitor.start()
        app.state.monitor = monitor


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level, settings.service_name)
    masker = PiiMasker.from_config(ConfigStore(settings.config_dir).guardrails.get("pii", {}))
    tracing.init_tracing(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key.get_secret_value() if settings.langfuse_secret_key else None,
        host=settings.langfuse_host, environment=settings.app_env, release=__version__, masker=masker.mask,
    )

    try:
        container = build_container(settings)
    except DependencyError as exc:
        logger.critical("cannot start: %s", exc)
        raise
    set_container(container)

    mcp_server = build_mcp_server()
    root_tools = ToolClient(mcp_server)
    set_root_client(root_tools)
    app.state.tools = await root_tools.adiscover()
    validate_registry(container.config.agents, app.state.tools)
    logger.info("discovered %s MCP tools", len(app.state.tools))

    runner = WorkflowRunner(container)
    app.state.runner = runner

    a2a_apps = build_a2a_apps(base_url=settings.public_base_url,
                              token=settings.a2a_shared_token.get_secret_value())
    mcp_http = mcp_server.streamable_http_app(streamable_http_path="/", host="0.0.0.0")
    app.state.a2a_apps = a2a_apps

    async with AsyncExitStack() as stack:
        for a2a_app in a2a_apps:  # mounted apps do not get lifespan events; run them here
            await stack.enter_async_context(a2a_app.starlette.router.lifespan_context(a2a_app.starlette))
            MOUNTS[a2a_app.key].app = a2a_app.asgi
        await stack.enter_async_context(mcp_http.router.lifespan_context(mcp_http))
        MOUNTS["mcp"].app = mcp_http

        app.state.ready = True
        threading.Thread(target=_background_startup, args=(app, runner, root_tools), daemon=True,
                         name="startup-tasks").start()
        logger.info("agent service ready (llm_mode=%s, tracing=%s)", settings.llm_mode,
                    "on" if tracing.is_enabled() else "off")
        try:
            yield
        finally:
            app.state.ready = False
            if monitor := getattr(app.state, "monitor", None):
                monitor.stop()
            tracing.flush()
            container.close()


app = FastAPI(
    title="AI Invoice Auditor - agent service",
    version=__version__,
    description="LangGraph + Google ADK agents for multilingual invoice auditing and RAG.",
    lifespan=lifespan,
)
app.state.ready = False
app.include_router(health.router)
app.include_router(invoices.router)
app.include_router(rag.router)
app.mount("/a2a/translation", MOUNTS["translation"])
app.mount("/a2a/reporting", MOUNTS["reporting"])
app.mount("/mcp", MOUNTS["mcp"])
