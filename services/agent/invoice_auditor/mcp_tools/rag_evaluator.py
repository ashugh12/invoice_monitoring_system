"""RAG-Evaluator Tool: scores an answer on the RAG triad (answer relevance, context
relevance, groundedness). LLM-as-judge with a deterministic heuristic fallback."""

import json
import re
from typing import Any

from invoice_auditor.container import get_container
from invoice_auditor.infrastructure.llm_gateway import parse_json_object
from invoice_auditor.observability import tracing
from invoice_auditor.rag_core.scoring import heuristic_triad

_CITATION = re.compile(r"\[S\d+\]")
METRICS = ("answer_relevance", "context_relevance", "groundedness")


@tracing.observe(name="rag-triad", as_type="evaluator")
def evaluate(question: str, answer: str, contexts: list[str]) -> dict[str, Any]:
    c = get_container()
    plain_answer = _CITATION.sub("", answer)
    heuristic = heuristic_triad(question, plain_answer, contexts)
    result = c.gateway.complete(
        "rag_reflection",
        {"question": question, "context": "\n\n".join(contexts), "answer": answer},
        fallback=lambda: json.dumps({**heuristic, "rationale": "heuristic evaluation (no LLM judge)"}),
    )
    try:
        data = parse_json_object(result.text)
        scores = {m: min(max(float(data[m]), 0.0), 1.0) for m in METRICS}
        rationale = str(data.get("rationale", ""))[:300]
        method = "heuristic" if result.source == "fallback" else "llm_judge"
    except (ValueError, KeyError, TypeError):
        scores, rationale, method = heuristic, "judge output unparseable; heuristic used", "heuristic"
    overall = round(sum(scores.values()) / len(scores), 3)
    for name, value in {**scores, "rag_overall": overall}.items():
        tracing.score_trace(name, value, comment=method)
    return {**scores, "overall": overall, "method": method, "rationale": rationale}
