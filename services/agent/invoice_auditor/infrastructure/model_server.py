"""Start-up check for the open-source model server (Ollama).

A missing server or an unpulled model is a configuration error, so the agent fails fast
with the exact command that fixes it. A model server that goes away *later* is treated as
a transient outage: the gateway falls back and the system keeps working, more slowly and
with invoices routed to human review."""

import logging
import time

import httpx

logger = logging.getLogger(__name__)


class ModelServerError(RuntimeError):
    pass


def _normalise(name: str) -> str:
    return name if ":" in name else f"{name}:latest"


def available_models(api_base: str, timeout: float = 5.0) -> set[str]:
    response = httpx.get(f"{api_base.rstrip('/')}/api/tags", timeout=timeout)
    response.raise_for_status()
    return {_normalise(m.get("name") or m.get("model", "")) for m in response.json().get("models", [])}


def check_ollama(api_base: str, required: set[str], *, attempts: int = 6, delay: float = 5.0) -> None:
    pull_hint = " && ".join(f"ollama pull {m}" for m in sorted(required))
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            present = available_models(api_base)
            missing = sorted(m for m in required if _normalise(m) not in present)
            if missing:
                raise ModelServerError(
                    f"Ollama at {api_base} is running but these models are not pulled: {', '.join(missing)}. "
                    f"Run: {pull_hint}")
            logger.info("ollama ready at %s with %s", api_base, ", ".join(sorted(required)))
            return
        except ModelServerError:
            raise
        except httpx.HTTPError as exc:
            last_error = exc
            logger.warning("ollama not reachable at %s (attempt %s/%s): %s", api_base, attempt, attempts, exc)
            time.sleep(delay)
    raise ModelServerError(
        f"Ollama is not reachable at {api_base} ({last_error}). Start Ollama on the host (macOS/Windows app, "
        f"or 'OLLAMA_HOST=0.0.0.0 ollama serve' on Linux) and run: {pull_hint}; or start the bundled server with "
        f"'docker compose -f compose.yaml -f compose.ollama.yaml up -d'. For offline mode set LLM_MODE=mock.")


def server_status(api_base: str | None) -> str:
    if not api_base:
        return "not configured"
    try:
        available_models(api_base, timeout=2.0)
        return "ok"
    except Exception:
        return "unreachable"
