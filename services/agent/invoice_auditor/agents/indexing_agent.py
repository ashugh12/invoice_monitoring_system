"""Indexing Agent (LangGraph): writes the stored invoice and report text into Qdrant.

Non-fatal: if the vector index is temporarily unavailable the audit still completes, and
the index can be rebuilt from PostgreSQL later (POST /rag/reindex or at start-up)."""

from typing import Any

from invoice_auditor.agents.base import AgentNode


class IndexingAgent(AgentNode):
    name = "indexing_agent"
    fatal = False

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        result = self.tools.call("vector_indexer", invoice_id=state["invoice_id"])
        detail = result["details"][0] if result.get("details") else {}
        return {"_detail": f"{result['chunks']} chunks {detail.get('by_source', {})}"}
