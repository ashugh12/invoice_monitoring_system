"""Response-Synthesizer Tool: answers from the ranked context through LiteLLM, citing [S#].

Offline fallback: an extractive answer made of the context lines most relevant to the
question (fully grounded by construction)."""

from typing import Any

from invoice_auditor.container import get_container
from invoice_auditor.rag_core.scoring import lexical_score, tokens


def format_context(chunks: list[dict[str, Any]]) -> str:
    return "\n\n".join(f"[S{i}] {c['chunk_text']}" for i, c in enumerate(chunks, start=1))


def extractive_answer(question: str, chunks: list[dict[str, Any]], max_lines: int = 4) -> str:
    candidates: list[tuple[float, int, str]] = []
    for index, chunk in enumerate(chunks, start=1):
        for line in chunk["chunk_text"].splitlines()[1:]:  # skip the [source | invoice] header line
            # prefer informative lines over short labels that merely repeat the question's identifiers
            score = lexical_score(question, line) * min(1.0, len(tokens(line)) / 10)
            if score > 0 and len(line.strip()) > 8:
                candidates.append((score, index, line.strip()))
    if not candidates:
        return "The processed invoices and reports do not contain information that answers this question."
    top = max(c[0] for c in candidates)
    best = [c for c in sorted(candidates, key=lambda c: c[0], reverse=True) if c[0] >= 0.5 * top][:max_lines]
    return " ".join(f"{line} [S{index}]" for _, index, line in best)


def synthesize(question: str, chunks: list[dict[str, Any]]) -> dict[str, Any]:
    c = get_container()
    masked = [{**ch, "chunk_text": c.pii.mask(ch["chunk_text"])} for ch in chunks]
    context = format_context(masked)
    result = c.gateway.complete(
        "rag_generation",
        {"context": context, "question": question},
        fallback=lambda: extractive_answer(question, masked),
    )
    citations = [
        {"label": f"S{i}", "invoice_id": ch.get("invoice_id"), "invoice_number": ch.get("invoice_number"),
         "source_type": ch.get("source_type"), "vendor": ch.get("vendor")}
        for i, ch in enumerate(masked, start=1)
    ]
    return {"answer": result.text.strip(), "source": result.source, "model": result.model,
            "citations": citations, "context": context}
