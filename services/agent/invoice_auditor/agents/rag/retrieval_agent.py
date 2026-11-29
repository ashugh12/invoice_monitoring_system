"""Retrieval Agent: embeds the query and runs a (filtered) similarity search.

Each retry widens the search: attempt 2 rewrites the question into a keyword query,
attempt 3+ also retrieves more chunks."""

import re
from typing import Any

from invoice_auditor.agents.base import AgentNode
from invoice_auditor.rag_core.scoring import tokens


class RetrievalAgent(AgentNode):
    name = "retrieval_agent"

    def _rewrite(self, question: str) -> str:
        keywords = " ".join(dict.fromkeys(tokens(question)))
        result = self.c.gateway.complete("rag_query_rewrite", {"question": question}, fallback=lambda: keywords)
        return re.sub(r"\s+", " ", result.text).strip() or keywords

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        attempt = state.get("attempt", 0) + 1
        question = state["question"]
        query = question if attempt == 1 else self._rewrite(question)
        top_k = self.c.settings.rag_top_k + 4 * (attempt - 1)
        result = self.tools.call("semantic_retriever", query=query, top_k=top_k,
                                 invoice_ids=state.get("invoice_ids") or None, vendor=state.get("vendor"))
        return {"attempt": attempt, "search_query": query, "top_k": top_k, "retrieved": result["chunks"],
                "_detail": f"attempt {attempt}: {len(result['chunks'])} chunks for '{query[:60]}'"}
