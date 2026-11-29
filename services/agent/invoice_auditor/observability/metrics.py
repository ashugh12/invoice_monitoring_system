"""Prometheus metrics exposed on GET /metrics of the agent service."""

import time
from collections.abc import Iterator
from contextlib import contextmanager

from prometheus_client import Counter, Histogram

FILES_DETECTED = Counter("invoice_files_detected_total", "Files seen by the invoice monitor", ["outcome"])
INVOICES_COMPLETED = Counter("invoices_completed_total", "Invoices that finished a workflow run", ["outcome"])
WORKFLOW_SECONDS = Histogram(
    "invoice_workflow_seconds", "End-to-end processing time of one invoice",
    buckets=(1, 2, 5, 10, 20, 30, 60, 120, 300, 600),
)
AGENT_SECONDS = Histogram("agent_step_seconds", "Duration of each agent step", ["agent", "status"])
TOOL_CALLS = Counter("mcp_tool_calls_total", "MCP tool invocations", ["tool", "status"])
A2A_CALLS = Counter("a2a_calls_total", "Agent-to-Agent protocol calls", ["agent", "status"])
LLM_CALLS = Counter("llm_calls_total", "LLM gateway calls by outcome", ["prompt", "source"])
LLM_SECONDS = Histogram("llm_call_seconds", "LLM call latency (cache misses only)", ["prompt"])
LLM_TOKENS = Counter("llm_tokens_total", "Tokens consumed", ["model", "kind"])
RAG_QUERIES = Counter("rag_queries_total", "Questions answered", ["route", "passed"])
RAG_ATTEMPTS = Histogram("rag_attempts", "Retrieve-generate-reflect cycles per question", buckets=(1, 2, 3, 4, 5))
GUARDRAIL_EVENTS = Counter("guardrail_events_total", "Responsible-AI guardrail triggers", ["guardrail", "action"])


@contextmanager
def timed_agent_step(agent: str) -> Iterator[None]:
    started = time.perf_counter()
    status = "ok"
    try:
        yield
    except Exception:
        status = "error"
        raise
    finally:
        AGENT_SECONDS.labels(agent=agent, status=status).observe(time.perf_counter() - started)
