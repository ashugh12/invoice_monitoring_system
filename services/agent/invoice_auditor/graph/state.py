"""State definitions for the two LangGraph workflows.

The state is the contract between agents: each node reads the keys it needs and returns
only the keys it produces. Values are JSON-compatible (pydantic models dumped with
mode="json"), so every checkpoint written to the `langgraph` schema is a faithful snapshot
from which a crashed or paused run can resume.

Keys annotated with a reducer (operator.add) are append-only: several nodes contribute to
them and nothing is overwritten.
"""

import operator
from typing import Annotated, Any, Literal, TypedDict


class AgentStep(TypedDict, total=False):
    """One entry of the audit trail of agent executions inside a run."""

    agent: str
    framework: str  # langgraph | google_adk
    transport: str  # in_process | a2a | mcp_fallback
    status: Literal["ok", "error", "warning"]
    duration_ms: int
    detail: str


class InvoiceState(TypedDict, total=False):
    """State of the invoice audit workflow (processing and revalidation graphs)."""

    # identity, set by the Invoice-Monitor Agent (or the API) before the graph starts
    invoice_id: str
    thread_id: str
    file_path: str
    file_name: str
    file_type: str  # pdf | docx | image
    checksum: str
    trigger: Literal["initial", "human_correction"]

    # Extractor Agent
    extraction: dict[str, Any]  # method, page_count, warnings, raw_text (tables are not kept in state)
    detected_language: str
    fields: dict[str, Any]  # InvoiceFields; refined by the Translation Agent

    # Translation Agent (Google ADK, via A2A)
    translation: dict[str, Any]  # TranslationResult

    # Validation agents
    data_validation: dict[str, Any]  # DataValidationResult
    business_validation: dict[str, Any]  # BusinessValidationResult

    # Reporting Agent (Google ADK, via A2A)
    report: dict[str, Any]  # AuditReport
    run_number: int
    run_id: int

    # Human-in-the-loop
    review: dict[str, Any]  # {"decision", "reviewer", "comment"} supplied on resume
    applied_feedback_ids: list[int]  # corrections consumed by a revalidation run

    # cross-cutting, append-only
    rai_flags: Annotated[list[dict[str, Any]], operator.add]
    agent_steps: Annotated[list[AgentStep], operator.add]
    errors: Annotated[list[dict[str, Any]], operator.add]

    status: Literal["running", "failed", "awaiting_review", "completed"]


class RAGState(TypedDict, total=False):
    """State of the question-answering workflow (one question per run)."""

    question: str
    invoice_ids: list[str]  # scope: chosen in the UI or resolved from invoice numbers in the question
    vendor: str | None

    route: Literal["sql", "rag", "blocked"]
    attempt: int  # retrieve -> augment -> generate -> reflect cycles so far
    search_query: str
    top_k: int
    source_types: list[str] | None

    retrieved: list[dict[str, Any]]  # Retrieval Agent output
    context_chunks: list[dict[str, Any]]  # Augmentation Agent output (re-ranked)
    answer: str  # Generation Agent output
    answer_source: str  # llm | cache | fallback
    citations: list[dict[str, Any]]
    scores: dict[str, Any]  # Reflection Agent: RAG triad + overall

    attempts: Annotated[list[dict[str, Any]], operator.add]  # history of every cycle
    best: dict[str, Any]  # best-scoring attempt so far
    final: dict[str, Any]  # what the API returns

    agent_steps: Annotated[list[AgentStep], operator.add]
    errors: Annotated[list[dict[str, Any]], operator.add]
    status: Literal["running", "failed", "completed"]
