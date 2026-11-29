"""Redis cache for values that can always be recomputed (LLM responses, translations,
embeddings). Every key has a TTL. If Redis is flushed or down the system only gets slower:
cache errors are logged and treated as misses, never raised."""

import hashlib
import json
import logging
from typing import Any

import redis

logger = logging.getLogger(__name__)


def cache_key(namespace: str, *parts: Any) -> str:
    digest = hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    return f"{namespace}:{digest}"


class Cache:
    def __init__(self, url: str) -> None:
        self._redis = redis.Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2, decode_responses=True)

    def ping(self) -> bool:
        try:
            return bool(self._redis.ping())
        except redis.RedisError:
            return False

    def get_json(self, key: str) -> Any | None:
        try:
            raw = self._redis.get(key)
        except redis.RedisError as exc:
            logger.warning("cache read failed (%s); continuing without cache", exc)
            return None
        return json.loads(raw) if raw else None

    def set_json(self, key: str, value: Any, ttl_seconds: int) -> None:
        try:
            self._redis.set(key, json.dumps(value, default=str), ex=ttl_seconds)
        except redis.RedisError as exc:
            logger.warning("cache write failed (%s); continuing without cache", exc)
