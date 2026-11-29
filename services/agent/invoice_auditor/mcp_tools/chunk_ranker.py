"""Chunk-Ranker Tool: hybrid re-ranking (vector similarity + lexical overlap + intent boosts)."""

import hashlib
import re
from typing import Any

from invoice_auditor.rag_core.scoring import lexical_score

_WHY = re.compile(r"\b(why|flag\w*|discrepanc\w*|reject\w*|review\w*|mismatch\w*|issue\w*|problem\w*|recommend\w*)\b", re.I)
_FACT = re.compile(r"\b(total|amount|price|quantity|qty|date|due|currency|po|purchase order|line|item|tax|vat)\b", re.I)


def rank(query: str, chunks: list[dict[str, Any]], top_n: int = 4, vector_weight: float = 0.65) -> dict[str, Any]:
    seen: set[str] = set()
    ranked: list[dict[str, Any]] = []
    for chunk in chunks:
        text = chunk.get("chunk_text", "")
        digest = hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        lexical = lexical_score(query, text)
        boost = 0.0
        if _WHY.search(query) and chunk.get("source_type") == "report":
            boost += 0.12
        if _FACT.search(query) and chunk.get("source_type") == "invoice_fields":
            boost += 0.08
        score = vector_weight * float(chunk.get("score", 0.0)) + (1 - vector_weight) * lexical + boost
        ranked.append({**chunk, "vector_score": chunk.get("score", 0.0), "lexical_score": round(lexical, 4),
                       "rerank_score": round(score, 4)})
    ranked.sort(key=lambda c: c["rerank_score"], reverse=True)
    return {"ranked": ranked[:top_n], "considered": len(chunks)}
