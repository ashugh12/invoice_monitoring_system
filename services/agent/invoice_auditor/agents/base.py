"""Common behaviour of every LangGraph agent node.

Each agent:
  * has a persona and an allow-list of MCP tools from configs/agents.yaml
  * runs inside a typed Langfuse "agent" observation and a Prometheus timer
  * never lets an exception escape: it records the error in state and marks the run failed,
    so the graph routes to the failure handler and the audit trail records why
  * lets LangGraph interrupts (human review) pass through untouched
"""

import logging
import time
from typing import Any

from langgraph.errors import GraphBubbleUp

from invoice_auditor.container import Container, get_container
from invoice_auditor.logging_config import agent_var, invoice_id_var
from invoice_auditor.mcp_tools.client import ToolClient, tools_for
from invoice_auditor.observability import metrics, tracing

logger = logging.getLogger(__name__)


class AgentNode:
    name: str = "agent"
    fatal: bool = True  # non-fatal agents (e.g. indexing) record a warning instead of failing the run

    def __init__(self) -> None:
        self.spec: dict[str, Any] = get_container().config.agents.get(self.name, {})

    @property
    def c(self) -> Container:
        return get_container()

    @property
    def tools(self) -> ToolClient:
        return tools_for(self.name)

    @property
    def framework(self) -> str:
        return self.spec.get("framework", "langgraph")

    def run(self, state: dict[str, Any]) -> dict[str, Any]:  # pragma: no cover - abstract
        raise NotImplementedError

    def __call__(self, state: dict[str, Any]) -> dict[str, Any]:
        agent_token = agent_var.set(self.name)
        invoice_token = invoice_id_var.set(state.get("invoice_id"))
        started = time.perf_counter()
        try:
            with metrics.timed_agent_step(self.name):
                update = tracing.observe(name=self.name, as_type="agent", capture_input=False)(self.run)(state)
            step = {"agent": self.name, "framework": self.framework, "status": "ok",
                    "transport": update.pop("_transport", "in_process"),
                    "duration_ms": int((time.perf_counter() - started) * 1000)}
            if detail := update.pop("_detail", None):
                step["detail"] = detail
            update.setdefault("agent_steps", []).append(step)
            return update
        except GraphBubbleUp:
            raise  # interrupt for human review: let LangGraph pause the run
        except Exception as exc:
            logger.exception("%s failed: %s", self.name, exc)
            step = {"agent": self.name, "framework": self.framework, "status": "error" if self.fatal else "warning",
                    "duration_ms": int((time.perf_counter() - started) * 1000), "detail": str(exc)[:500]}
            update: dict[str, Any] = {"agent_steps": [step], "errors": [{"agent": self.name, "error": str(exc)[:1000]}]}
            if self.fatal:
                update["status"] = "failed"
            return update
        finally:
            agent_var.reset(agent_token)
            invoice_id_var.reset(invoice_token)

    def llm_note(self, prompt: str, variables: dict[str, Any]) -> str | None:
        """Optional plain-English explanation of rule findings (only when an LLM is available)."""
        if not (self.spec.get("uses_llm") and self.c.gateway.available):
            return None
        try:
            return self.c.gateway.complete(prompt, variables).text.strip() or None
        except Exception as exc:
            logger.warning("%s note skipped: %s", self.name, exc)
            return None
