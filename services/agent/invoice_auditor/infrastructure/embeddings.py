"""Text embeddings for the RAG index.

ollama mode  : BGE-M3 (open-source, MIT, multilingual, 1024 dimensions) on the Ollama server
bedrock mode : Cohere Embed Multilingual v3 on AWS Bedrock via LiteLLM (1024 dimensions)
mock mode    : deterministic feature hashing of words and word pairs, same dimension, so the
               full indexing/retrieval path runs offline in CI
Embeddings are cached in Redis because they are recomputable.
"""

import hashlib
import logging
import math
import re

from invoice_auditor.infrastructure.cache import Cache, cache_key
from invoice_auditor.observability import tracing
from invoice_auditor.settings import Settings

logger = logging.getLogger(__name__)
_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
_BATCH = 64


def hashed_embedding(text: str, dim: int) -> list[float]:
    tokens = [t.lower().rstrip("s") if len(t) > 3 else t.lower() for t in _TOKEN.findall(text or "")]
    features = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:], strict=False)]
    vector = [0.0] * dim
    for feature in features:
        digest = hashlib.sha1(feature.encode("utf-8"), usedforsecurity=False).digest()
        index = int.from_bytes(digest[:4], "big") % dim
        vector[index] += 1.0 if digest[4] % 2 == 0 else -1.0
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


class EmbeddingService:
    def __init__(self, settings: Settings, cache: Cache) -> None:
        self.settings = settings
        self.cache = cache
        self.dim = settings.embedding_dim
        self.model = settings.embedding_model if settings.llm_live else f"hashing-{self.dim}"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts, input_type="search_document")

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text], input_type="search_query")[0]

    def _litellm_target(self, input_type: str) -> tuple[str, dict]:
        """LiteLLM model id and arguments for the configured embedding model.

        Ollama models are called through Ollama's OpenAI-compatible /v1/embeddings API with
        LiteLLM's OpenAI provider: LiteLLM 1.111's native Ollama embedding handler fails on an
        internal logging call, while the OpenAI path is mature and returns identical vectors."""
        if self.model.startswith("ollama/") and self.settings.llm_api_base:
            base = self.settings.llm_api_base.rstrip("/")
            return "openai/" + self.model.split("/", 1)[1], {"api_base": f"{base}/v1", "api_key": "ollama"}
        extra: dict = {"input_type": input_type} if "cohere" in self.model else {}
        return self.model, extra

    @tracing.observe(name="embed", as_type="embedding", capture_input=False, capture_output=False)
    def _embed(self, texts: list[str], *, input_type: str) -> list[list[float]]:
        if not self.settings.llm_live:
            return [hashed_embedding(t, self.dim) for t in texts]

        results: list[list[float] | None] = [None] * len(texts)
        missing: list[int] = []
        for i, text in enumerate(texts):
            hit = self.cache.get_json(cache_key("emb", self.model, input_type, text))
            if hit:
                results[i] = hit
            else:
                missing.append(i)

        import litellm

        model, extra = self._litellm_target(input_type)
        for start in range(0, len(missing), _BATCH):
            batch = missing[start : start + _BATCH]
            response = litellm.embedding(model=model, input=[texts[i] for i in batch],
                                         timeout=self.settings.llm_timeout_seconds, **extra)
            for i, item in zip(batch, response.data, strict=True):
                vector = item["embedding"] if isinstance(item, dict) else item.embedding
                results[i] = vector
                self.cache.set_json(cache_key("emb", self.model, input_type, texts[i]), vector,
                                    self.settings.embedding_cache_ttl_seconds)
        tracing.update_generation(model=self.model, metadata={"texts": len(texts), "cache_misses": len(missing)})
        return [r for r in results if r is not None]
