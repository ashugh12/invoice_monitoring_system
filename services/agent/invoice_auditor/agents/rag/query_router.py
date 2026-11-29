"""Entry of the RAG workflow (part of the Retrieval Agent's role: it accepts the user query).

Applies the question guardrails, scopes the question to invoices it mentions, and answers
structured questions directly with SQL. Everything else goes to vector retrieval."""

from typing import Any

from invoice_auditor.agents.base import AgentNode
from invoice_auditor.rag_core.sql_intents import answer_intent, match_intent


class QueryRouter(AgentNode):
    name = "retrieval_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        question = state["question"].strip()
        decision = self.c.question_policy.check(question)
        if not decision.allowed:
            return {"route": "blocked", "final": {"answer": decision.message, "route": "blocked",
                                                  "guardrail": decision.reason, "passed": False},
                    "_detail": f"blocked: {decision.reason}"}

        lowered = question.lower()
        mentioned = [r for r in self.c.repo.invoice_numbers() if r["invoice_number"].lower() in lowered]
        if intent := match_intent(question, mentioned):
            result = answer_intent(intent, self.c.repo)
            return {"route": "sql", "final": {**result, "route": "sql", "intent": intent.kind, "passed": True},
                    "_detail": f"sql intent {intent.kind}"}

        invoice_ids = state.get("invoice_ids") or [m["invoice_id"] for m in mentioned]
        return {"route": "rag", "invoice_ids": invoice_ids, "attempt": 0, "search_query": question,
                "top_k": self.c.settings.rag_top_k,
                "_detail": f"rag, scope={len(invoice_ids) or 'all'} invoice(s)"}
