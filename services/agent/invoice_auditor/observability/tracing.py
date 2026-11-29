"""Langfuse tracing for agents, tools, LLM generations, retrieval and evaluation.

Every invoice becomes one trace (session = invoice id) containing typed observations:
    agent      - each LangGraph / ADK agent step
    tool       - each MCP tool invocation
    generation - each LLM call (model, tokens, latency, cache hit)
    retriever  - vector search
    evaluator  - RAG-triad reflection (scores are also attached to the trace)
    guardrail  - Responsible-AI checks

Tracing is optional: without LANGFUSE_* keys every helper here is a cheap no-op, so the
code path is identical in CI and production. Trace payloads are masked (PII) and truncated.
"""

import functools
import inspect
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

logger = logging.getLogger(__name__)

_client: Any = None
_enabled = False
_MAX_STRING = 4000


def _mask_value(value: Any, masker: Callable[[str], str] | None) -> Any:
    if isinstance(value, str):
        text = masker(value) if masker else value
        return text if len(text) <= _MAX_STRING else text[:_MAX_STRING] + f"... [{len(text)} chars]"
    if isinstance(value, dict):
        return {k: _mask_value(v, masker) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_mask_value(v, masker) for v in value]
    return value


def init_tracing(*, public_key: str | None, secret_key: str | None, host: str | None,
                 environment: str, release: str, masker: Callable[[str], str] | None = None) -> bool:
    """Create the Langfuse client if credentials are configured. Returns True when enabled."""
    global _client, _enabled
    if not (public_key and secret_key):
        logger.info("langfuse tracing disabled (no LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY)")
        return False
    from langfuse import Langfuse

    _client = Langfuse(
        public_key=public_key,
        secret_key=secret_key,
        host=host,
        environment=environment,
        release=release,
        mask=lambda *, data, **_: _mask_value(data, masker),
    )
    _enabled = True
    logger.info("langfuse tracing enabled (host=%s)", host)
    return True


def is_enabled() -> bool:
    return _enabled


def observe(name: str, as_type: str = "span", *, capture_input: bool = True,
            capture_output: bool = True) -> Callable[[Callable], Callable]:
    """Decorator recording a typed Langfuse observation when tracing is enabled."""

    def decorator(fn: Callable) -> Callable:
        from langfuse import observe as lf_observe

        observed = lf_observe(name=name, as_type=as_type, capture_input=capture_input,
                              capture_output=capture_output)(fn)

        if inspect.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                return await (observed if _enabled else fn)(*args, **kwargs)

            return async_wrapper

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            return (observed if _enabled else fn)(*args, **kwargs)

        return wrapper

    return decorator


@contextmanager
def workflow_trace(name: str, *, session_id: str, tags: list[str] | None = None,
                   metadata: dict[str, Any] | None = None) -> Iterator[Any]:
    """Root observation for one workflow run; nested observations attach to it."""
    if not _enabled:
        yield None
        return
    from langfuse import propagate_attributes

    meta = {k: str(v)[:200] for k, v in (metadata or {}).items()}
    with _client.start_as_current_observation(name=name, as_type="chain", metadata=meta) as span, \
            propagate_attributes(session_id=session_id, tags=tags or [], trace_name=name, metadata=meta):
        yield span


def current_trace_id() -> str | None:
    if not _enabled:
        return None
    try:
        return _client.get_current_trace_id()
    except Exception:  # pragma: no cover - tracing must never break the workflow
        return None


def update_generation(**kwargs: Any) -> None:
    if _enabled:
        try:
            _client.update_current_generation(**kwargs)
        except Exception:  # pragma: no cover
            logger.debug("could not update generation", exc_info=True)


def update_span(**kwargs: Any) -> None:
    if _enabled:
        try:
            _client.update_current_span(**kwargs)
        except Exception:  # pragma: no cover
            logger.debug("could not update span", exc_info=True)


def score_trace(name: str, value: float, comment: str | None = None) -> None:
    if _enabled:
        try:
            _client.score_current_trace(name=name, value=float(value), data_type="NUMERIC", comment=comment)
        except Exception:  # pragma: no cover
            logger.debug("could not score trace", exc_info=True)


def flush() -> None:
    if _enabled:
        _client.flush()
