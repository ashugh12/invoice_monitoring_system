"""Semantic-Retriever Tool: embeds the query and runs a filtered similarity search."""

from typing import Any

from invoice_auditor.container import get_container
from invoice_auditor.observability import tracing


@tracing.observe(name="qdrant-search", as_type="retriever")
def retrieve(query: str, top_k: int = 8, invoice_ids: list[str] | None = None, vendor: str | None = None,
             source_types: list[str] | None = None) -> dict[str, Any]:
    c = get_container()
    vector = c.embeddings.embed_query(query)
    hits = c.vectors.search(vector, limit=top_k, invoice_ids=invoice_ids,
                            vendor_key=vendor.strip().lower() if vendor else None, source_types=source_types)
    return {"query": query, "chunks": hits,
            "filters": {"invoice_ids": invoice_ids, "vendor": vendor, "source_types": source_types}}
