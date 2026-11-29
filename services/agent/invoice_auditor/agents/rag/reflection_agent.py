"""Reflection Agent: scores the answer on the RAG triad and decides whether to retry.

The answer is shown when the average triad score is above the threshold (0.7); otherwise
the workflow retrieves again, up to RAG_MAX_RETRIES retries, and returns the best attempt."""

from typing import Any

from invoice_auditor.agents.base import AgentNode
from invoice_auditor.observability import metrics


def route_after_reflection(state: dict[str, Any]) -> str:
    from invoice_auditor.container import get_container

    settings = get_container().settings
    if state.get("status") == "failed":
        return "finalize"
    if state.get("scores", {}).get("overall", 0.0) > settings.rag_pass_threshold:
        return "finalize"
    if state.get("attempt", 1) < 1 + settings.rag_max_retries:
        return "retrieve"
    return "finalize"


class ReflectionAgent(AgentNode):
    name = "reflection_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        contexts = [c["chunk_text"] for c in state.get("context_chunks", [])]
        scores = self.tools.call("rag_evaluator", question=state["question"], answer=state.get("answer", ""),
                                 contexts=contexts)
        attempt = {
            "attempt": state.get("attempt", 1), "search_query": state.get("search_query"),
            "answer": state.get("answer", ""), "answer_source": state.get("answer_source"),
            "citations": state.get("citations", []), "scores": scores,
            "sources": [{"invoice_number": c.get("invoice_number"), "source_type": c.get("source_type"),
                         "rerank_score": c.get("rerank_score"), "preview": c["chunk_text"][:300]}
                        for c in state.get("context_chunks", [])],
        }
        best = state.get("best") or {}
        if scores["overall"] >= best.get("scores", {}).get("overall", -1):
            best = attempt
        return {"scores": scores, "attempts": [attempt], "best": best,
                "_detail": f"attempt {attempt['attempt']}: overall {scores['overall']} ({scores['method']})"}


class RagFinalizer(AgentNode):
    name = "generation_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        threshold = self.c.settings.rag_pass_threshold
        best = state.get("best") or {}
        if not best:
            answer = "Something went wrong while answering. Try again, or narrow the question to one invoice."
            final = {"answer": answer, "route": "rag", "passed": False, "attempts": 0, "error": state.get("errors")}
            metrics.RAG_QUERIES.labels(route="rag", passed="error").inc()
            return {"final": final, "status": "completed"}
        answer, masked = self.c.answer_policy.apply(best["answer"])
        passed = best["scores"]["overall"] > threshold
        attempts = len(state.get("attempts", []))
        metrics.RAG_QUERIES.labels(route="rag", passed=str(passed).lower()).inc()
        metrics.RAG_ATTEMPTS.observe(attempts)
        final = {
            "answer": answer, "route": "rag", "passed": passed, "threshold": threshold,
            "scores": best["scores"], "attempts": attempts, "best_attempt": best["attempt"],
            "answer_source": best["answer_source"], "citations": best["citations"], "sources": best["sources"],
            "pii_masked": masked, "invoice_scope": state.get("invoice_ids") or [],
            "history": [{"attempt": a["attempt"], "query": a["search_query"], "overall": a["scores"]["overall"]}
                        for a in state.get("attempts", [])],
        }
        return {"final": final, "status": "completed"}
