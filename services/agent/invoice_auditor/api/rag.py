"""Question answering for support agents (agentic RAG) and index management."""

from typing import Any

from fastapi import APIRouter, Depends

from invoice_auditor.api.dependencies import container, require_api_key, runner
from invoice_auditor.api.schemas import QuestionRequest
from invoice_auditor.container import Container
from invoice_auditor.graph.runner import WorkflowRunner
from invoice_auditor.mcp_tools.client import tools_for

router = APIRouter(prefix="/rag", tags=["rag"])


@router.post("/query")
def query(body: QuestionRequest, workflow: WorkflowRunner = Depends(runner)) -> dict[str, Any]:
    return workflow.ask(body.question, invoice_ids=body.invoice_ids, vendor=body.vendor, session_id=body.session_id)


@router.get("/index")
def index_status(c: Container = Depends(container)) -> dict[str, Any]:
    return {"collection": c.settings.qdrant_collection, "points": c.vectors.count(),
            "indexable_invoices": len(c.repo.indexable_invoice_ids()), "embedding_model": c.embeddings.model}


@router.post("/reindex", dependencies=[Depends(require_api_key)])
def reindex() -> dict[str, Any]:
    """Rebuild the whole vector index from PostgreSQL (no file is re-read, no OCR)."""
    result = tools_for("indexing_agent").call("vector_indexer")
    return {"invoices": result["invoices"], "chunks": result["chunks"]}
