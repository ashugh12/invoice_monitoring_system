"""Generation Agent: answers from the context through LiteLLM (open-source Qwen2.5 on Ollama by default)."""

from typing import Any

from invoice_auditor.agents.base import AgentNode


class GenerationAgent(AgentNode):
    name = "generation_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        result = self.tools.call("response_synthesizer", question=state["question"],
                                 chunks=state.get("context_chunks", []))
        return {"answer": result["answer"], "answer_source": result["source"], "citations": result["citations"],
                "_detail": f"answer via {result['source']} ({result['model']})"}
