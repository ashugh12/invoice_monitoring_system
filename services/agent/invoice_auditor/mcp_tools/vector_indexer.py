"""Vector-Indexer Tool: chunks the text stored in PostgreSQL, embeds it and writes it to
Qdrant. Reads nothing from the original files, so a lost index is rebuilt without OCR."""

from collections import Counter
from typing import Any

from invoice_auditor.container import get_container
from invoice_auditor.rag_core.chunking import build_chunks


def index_invoice(invoice_id: str) -> dict[str, Any]:
    c = get_container()
    chunks = build_chunks(c.repo.index_material(invoice_id), max_chars=c.settings.rag_chunk_chars,
                          overlap=c.settings.rag_chunk_overlap)
    vectors = c.embeddings.embed_documents([ch["chunk_text"] for ch in chunks])
    written = c.vectors.replace_invoice_chunks(invoice_id, vectors, chunks)
    c.repo.mark_indexed(invoice_id)
    return {"invoice_id": invoice_id, "chunks": written,
            "by_source": dict(Counter(ch["source_type"] for ch in chunks))}


def index_invoices(invoice_id: str | None = None) -> dict[str, Any]:
    """Index one invoice, or rebuild the whole collection from PostgreSQL when no id is given."""
    c = get_container()
    c.vectors.ensure_collection()
    ids = [invoice_id] if invoice_id else c.repo.indexable_invoice_ids()
    results = [index_invoice(i) for i in ids]
    return {"invoices": len(results), "chunks": sum(r["chunks"] for r in results), "details": results}
