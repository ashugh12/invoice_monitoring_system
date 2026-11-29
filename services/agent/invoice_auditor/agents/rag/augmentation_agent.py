"""Augmentation Agent: re-ranks retrieved chunks and keeps the best as context."""

from typing import Any

from invoice_auditor.agents.base import AgentNode


class AugmentationAgent(AgentNode):
    name = "augmentation_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        top_n = self.c.settings.rag_context_chunks + max(0, state.get("attempt", 1) - 1)
        result = self.tools.call("chunk_ranker", query=state["question"], chunks=state.get("retrieved", []),
                                 top_n=top_n)
        return {"context_chunks": result["ranked"],
                "_detail": f"kept {len(result['ranked'])} of {result['considered']}"}
