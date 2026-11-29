"""MCP server exposing every tool. Agents never import tool functions directly: they
discover tools by name over MCP and invoke them through the protocol.

Transports:
  * in-process (memory streams) for agents running in this service
  * streamable HTTP at /mcp for external MCP clients (e.g. Claude Desktop, MCP Inspector)
"""

import functools
import logging
from collections.abc import Callable
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from invoice_auditor import __version__
from invoice_auditor.mcp_tools import (
    business_validation,
    chunk_ranker,
    data_completeness_checker,
    data_harvester,
    insight_reporter,
    invoice_watcher,
    lang_bridge,
    rag_evaluator,
    response_synthesizer,
    semantic_retriever,
    vector_indexer,
)
from invoice_auditor.observability import metrics, tracing

logger = logging.getLogger(__name__)

# (tool name, implementation, description shown to MCP clients)
TOOLS: list[tuple[str, Callable[..., dict[str, Any]], str]] = [
    ("invoice_watcher", invoice_watcher.scan_incoming,
     "List settled files in the incoming invoice folder with checksum, routed file type and whether the "
     "content has already been audited."),
    ("data_harvester", data_harvester.harvest,
     "Extract raw text, tables and key invoice fields from a PDF, DOCX or scanned image (OCR fallback)."),
    ("lang_bridge", lang_bridge.translate,
     "Detect the language of invoice text and translate it (plus optional segments) into English with a "
     "confidence score. Cached; falls back to an offline glossary."),
    ("data_completeness_checker", data_completeness_checker.check_completeness,
     "Check invoice fields for completeness, format and internal arithmetic against configs/rules.yaml."),
    ("business_validation", business_validation.validate_against_erp,
     "Compare invoice fields with the purchase order, vendor and SKU master data from the ERP API."),
    ("insight_reporter", insight_reporter.create_report,
     "Assemble the audit report: discrepancy summary, missing fields, translation confidence and the "
     "rule-based recommendation."),
    ("vector_indexer", vector_indexer.index_invoices,
     "Chunk and embed stored invoice and report text into the vector index; rebuilds everything when no "
     "invoice id is given."),
    ("semantic_retriever", semantic_retriever.retrieve,
     "Semantic similarity search over indexed invoices, optionally filtered by invoice, vendor or source type."),
    ("chunk_ranker", chunk_ranker.rank,
     "Re-rank retrieved chunks by combined vector and lexical relevance and keep the best ones."),
    ("response_synthesizer", response_synthesizer.synthesize,
     "Generate a cited natural-language answer from ranked context."),
    ("rag_evaluator", rag_evaluator.evaluate,
     "Score an answer on the RAG triad: answer relevance, context relevance and groundedness."),
]


def _instrument(name: str, fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    traced = tracing.observe(name=f"tool:{name}", as_type="tool", capture_input=False)(fn)

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            result = traced(*args, **kwargs)
        except ToolError:
            metrics.TOOL_CALLS.labels(tool=name, status="error").inc()
            raise
        except Exception as exc:
            metrics.TOOL_CALLS.labels(tool=name, status="error").inc()
            logger.warning("tool %s failed: %s", name, exc)
            raise ToolError(f"{type(exc).__name__}: {exc}") from exc
        metrics.TOOL_CALLS.labels(tool=name, status="ok").inc()
        return result

    return wrapper


def build_mcp_server() -> MCPServer:
    server = MCPServer(
        name="invoice-auditor-tools",
        version=__version__,
        instructions="Tools for multilingual invoice extraction, validation, reporting and RAG.",
    )
    for name, fn, description in TOOLS:
        server.tool(name=name, description=description)(_instrument(name, fn))
    return server
