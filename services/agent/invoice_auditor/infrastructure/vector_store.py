"""Qdrant access. The collection is a derived index: it can always be rebuilt from the text
stored in PostgreSQL, so losing the Qdrant volume is a rebuild, not data loss."""

import logging
import uuid
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http import models as qm

logger = logging.getLogger(__name__)

PAYLOAD_INDEXES = ("invoice_id", "source_type", "vendor_key", "language")
_NAMESPACE = uuid.UUID("6f1c2a52-6d7e-4d1a-9a3b-1c9f2e4b8a10")


def point_id(invoice_id: str, source_type: str, index: int) -> str:
    """Deterministic ids make re-indexing idempotent."""
    return str(uuid.uuid5(_NAMESPACE, f"{invoice_id}:{source_type}:{index}"))


class VectorStore:
    def __init__(self, url: str, collection: str, dim: int, *, timeout: float = 5.0) -> None:
        self.collection = collection
        self.dim = dim
        self.client = QdrantClient(url=url, timeout=int(max(timeout, 1)))

    def ping(self) -> bool:
        try:
            self.client.get_collections()
            return True
        except Exception:
            return False

    def ensure_collection(self) -> bool:
        """Create the collection if needed. Returns True if it was (re)created and is empty."""
        if self.client.collection_exists(self.collection):
            info = self.client.get_collection(self.collection)
            size = info.config.params.vectors.size  # type: ignore[union-attr]
            if size == self.dim:
                return False
            logger.warning("collection %s has dim %s, expected %s: recreating", self.collection, size, self.dim)
            self.client.delete_collection(self.collection)
        self.client.create_collection(
            self.collection, vectors_config=qm.VectorParams(size=self.dim, distance=qm.Distance.COSINE)
        )
        for name in PAYLOAD_INDEXES:
            self.client.create_payload_index(self.collection, field_name=name, field_schema=qm.PayloadSchemaType.KEYWORD)
        logger.info("created qdrant collection %s (dim=%s)", self.collection, self.dim)
        return True

    def replace_invoice_chunks(self, invoice_id: str, vectors: list[list[float]], payloads: list[dict[str, Any]]) -> int:
        self.client.delete(
            self.collection,
            points_selector=qm.FilterSelector(filter=qm.Filter(must=[_match("invoice_id", invoice_id)])),
            wait=True,
        )
        points = [
            qm.PointStruct(id=point_id(invoice_id, p["source_type"], p["chunk_index"]), vector=v, payload=p)
            for v, p in zip(vectors, payloads, strict=True)
        ]
        if points:
            self.client.upsert(self.collection, points=points, wait=True)
        return len(points)

    def search(self, vector: list[float], *, limit: int, invoice_ids: list[str] | None = None,
               vendor_key: str | None = None, source_types: list[str] | None = None) -> list[dict[str, Any]]:
        must: list[qm.Condition] = []
        if invoice_ids:
            must.append(qm.FieldCondition(key="invoice_id", match=qm.MatchAny(any=invoice_ids)))
        if vendor_key:
            must.append(_match("vendor_key", vendor_key))
        if source_types:
            must.append(qm.FieldCondition(key="source_type", match=qm.MatchAny(any=source_types)))
        result = self.client.query_points(
            self.collection, query=vector, query_filter=qm.Filter(must=must) if must else None,
            limit=limit, with_payload=True,
        )
        return [{"id": str(p.id), "score": float(p.score), **(p.payload or {})} for p in result.points]

    def count(self) -> int:
        if not self.client.collection_exists(self.collection):
            return 0
        return int(self.client.count(self.collection, exact=True).count)


def _match(key: str, value: str) -> qm.FieldCondition:
    return qm.FieldCondition(key=key, match=qm.MatchValue(value=value))
