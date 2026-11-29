"""Lexical relevance and RAG-triad heuristics.

Used by the Chunk-Ranker (hybrid re-ranking) and as the deterministic fallback of the
Reflection Agent when no LLM judge is available."""

import math
import re
from collections import Counter

_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "is", "are", "was", "were", "be", "by", "with",
    "what", "which", "who", "why", "how", "when", "where", "does", "did", "do", "this", "that", "these", "those",
    "it", "its", "as", "at", "from", "me", "my", "i", "we", "our", "you", "your", "there", "any", "all", "has",
    "have", "had", "can", "could", "should", "would", "about", "tell", "show", "give", "please", "much", "many",
}


def _stem(word: str) -> str:
    """Light suffix stripping so 'rejected'/'reject' and 'invoices'/'invoice' match."""
    if len(word) <= 4 or word.isdigit():
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    for suffix in ("ing", "ed"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokens(text: str) -> list[str]:
    return [_stem(t.lower()) for t in _TOKEN.findall(text or "") if t.lower() not in STOPWORDS]


def lexical_score(query: str, text: str) -> float:
    """BM25-flavoured overlap normalised to 0..1."""
    q = set(tokens(query))
    if not q:
        return 0.0
    counts = Counter(tokens(text))
    length_norm = 1.0 + math.log1p(sum(counts.values()) / 50.0)
    hits = sum(min(counts[t], 3) / (min(counts[t], 3) + 0.5) for t in q if counts[t])
    return min(1.0, hits / (len(q) * length_norm) * 1.4)


def coverage(subset_text: str, superset_text: str) -> float:
    a = set(tokens(subset_text))
    if not a:
        return 0.0
    return len(a & set(tokens(superset_text))) / len(a)


def heuristic_triad(question: str, answer: str, contexts: list[str]) -> dict[str, float]:
    context_all = "\n".join(contexts)
    answer_relevance = min(1.0, 0.25 + coverage(question, answer)) if answer.strip() else 0.0
    context_relevance = (sum(lexical_score(question, c) for c in contexts) / len(contexts)) if contexts else 0.0
    context_relevance = min(1.0, 0.2 + context_relevance) if contexts else 0.0
    sentences = [s for s in re.split(r"(?<=[.!?])\s+|\n+", answer) if len(tokens(s)) >= 3]
    if sentences:
        grounded = sum(1 for s in sentences if coverage(s, context_all) >= 0.6)
        groundedness = grounded / len(sentences)
    else:
        groundedness = 1.0 if answer.strip() and coverage(answer, context_all) >= 0.6 else 0.0
    return {
        "answer_relevance": round(answer_relevance, 3),
        "context_relevance": round(context_relevance, 3),
        "groundedness": round(groundedness, 3),
    }
