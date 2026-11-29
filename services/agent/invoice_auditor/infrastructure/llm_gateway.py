"""Single entry point for every LLM call in the system (LiteLLM, in-process).

Responsibilities, in order:
  1. render the versioned prompt template
  2. return a cached response when the same prompt was answered before (Redis, llm:{sha256})
  3. call the model (Ollama by default, or AWS Bedrock) through LiteLLM with timeout and retries
  4. on failure (or LLM_MODE=mock) use the caller's deterministic fallback, if it has one
  5. record a Langfuse generation and Prometheus metrics

The provider is configuration only: open-source models on Ollama (default), AWS Bedrock,
or offline fallbacks (LLM_MODE=mock). JSON prompts request JSON output, which Ollama
enforces with grammar-constrained decoding (important for small local models).

In production LiteLLM would run as its own gateway service for central rate limiting,
cost tracking and credential handling; see docs/design-decisions.md.
"""

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from invoice_auditor.infrastructure.cache import Cache, cache_key
from invoice_auditor.infrastructure.prompt_library import PromptLibrary
from invoice_auditor.observability import metrics, tracing
from invoice_auditor.settings import Settings

logger = logging.getLogger(__name__)


class LLMUnavailableError(RuntimeError):
    """No model response and no fallback available."""


@dataclass
class LLMResult:
    text: str
    source: str  # llm | cache | fallback
    model: str
    prompt: str
    usage: dict[str, int] = field(default_factory=dict)
    latency_ms: int = 0


def parse_json_object(text: str) -> dict[str, Any]:
    """Extract the first JSON object from a model response (tolerates code fences)."""
    cleaned = re.sub(r"```(?:json)?", "", text or "").strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in model response")
    return json.loads(cleaned[start : end + 1])


class LLMGateway:
    def __init__(self, settings: Settings, prompts: PromptLibrary, cache: Cache) -> None:
        self.settings = settings
        self.prompts = prompts
        self.cache = cache

    @property
    def available(self) -> bool:
        return self.settings.llm_live

    def complete(self, prompt_name: str, variables: dict[str, Any], *,
                 fallback: Callable[[], str] | None = None, use_cache: bool = True) -> LLMResult:
        prompt = self.prompts.render(prompt_name, **variables)
        return self.complete_messages(
            prompt.messages,
            model_role=prompt.model_role,
            temperature=prompt.temperature,
            max_tokens=prompt.max_tokens,
            json_mode=prompt.response_format == "json",
            prompt_name=f"{prompt.name}@v{prompt.version}",
            fallback=fallback,
            use_cache=use_cache,
        )

    @tracing.observe(name="llm-generation", as_type="generation", capture_input=False, capture_output=False)
    def complete_messages(self, messages: list[dict[str, str]], *, model_role: str, temperature: float = 0.0,
                          max_tokens: int = 1024, json_mode: bool = False, prompt_name: str = "adhoc",
                          fallback: Callable[[], str] | None = None, use_cache: bool = True) -> LLMResult:
        model = self.settings.model_for(model_role)
        key = cache_key("llm", model, messages, temperature, max_tokens)

        if use_cache and (hit := self.cache.get_json(key)):
            metrics.LLM_CALLS.labels(prompt=prompt_name, source="cache").inc()
            tracing.update_generation(name=prompt_name, model=model, input=messages, output=hit["text"],
                                      metadata={"cache": "hit"})
            return LLMResult(text=hit["text"], source="cache", model=model, prompt=prompt_name)

        if not self.available:
            return self._fallback(prompt_name, model, messages, fallback, reason="llm_mode=mock")

        started = time.perf_counter()
        try:
            import litellm

            litellm.drop_params = True  # ignore parameters a provider does not support
            extra: dict = dict(self.settings.provider_kwargs())
            if json_mode:
                extra["response_format"] = {"type": "json_object"}
            response = litellm.completion(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=self.settings.llm_timeout_seconds,
                num_retries=self.settings.llm_num_retries,
                **extra,
            )
        except Exception as exc:  # network, auth, throttling, model errors
            logger.warning("LLM call failed for %s on %s: %s", prompt_name, model, exc)
            metrics.LLM_CALLS.labels(prompt=prompt_name, source="error").inc()
            return self._fallback(prompt_name, model, messages, fallback, reason=str(exc)[:200], error=exc)

        latency = time.perf_counter() - started
        text = response.choices[0].message.content or ""
        usage = {
            "input": int(getattr(response.usage, "prompt_tokens", 0) or 0),
            "output": int(getattr(response.usage, "completion_tokens", 0) or 0),
        }
        metrics.LLM_CALLS.labels(prompt=prompt_name, source="llm").inc()
        metrics.LLM_SECONDS.labels(prompt=prompt_name).observe(latency)
        metrics.LLM_TOKENS.labels(model=model, kind="input").inc(usage["input"])
        metrics.LLM_TOKENS.labels(model=model, kind="output").inc(usage["output"])
        tracing.update_generation(name=prompt_name, model=model, input=messages, output=text, usage_details=usage,
                                  model_parameters={"temperature": temperature, "max_tokens": max_tokens},
                                  metadata={"cache": "miss"})
        if use_cache and text:
            self.cache.set_json(key, {"text": text, "model": model}, self.settings.llm_cache_ttl_seconds)
        return LLMResult(text=text, source="llm", model=model, prompt=prompt_name, usage=usage,
                         latency_ms=int(latency * 1000))

    def _fallback(self, prompt_name: str, model: str, messages: list[dict[str, str]],
                  fallback: Callable[[], str] | None, *, reason: str, error: Exception | None = None) -> LLMResult:
        if fallback is None:
            raise LLMUnavailableError(f"{prompt_name}: no LLM response ({reason})") from error
        text = fallback()
        metrics.LLM_CALLS.labels(prompt=prompt_name, source="fallback").inc()
        tracing.update_generation(name=prompt_name, model="deterministic-fallback", input=messages, output=text,
                                  metadata={"fallback_reason": reason}, level="WARNING")
        return LLMResult(text=text, source="fallback", model="deterministic-fallback", prompt=prompt_name)
