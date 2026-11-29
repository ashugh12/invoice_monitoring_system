"""Versioned prompt templates (configs/prompts/*.yaml) rendered with Jinja2.

StrictUndefined makes a missing variable an error instead of a silently empty prompt.
"""

from dataclasses import dataclass, field
from typing import Any

from jinja2 import Environment, StrictUndefined

from invoice_auditor.domain.config import ConfigStore


@dataclass
class RenderedPrompt:
    name: str
    version: int
    model_role: str
    temperature: float
    max_tokens: int
    response_format: str
    messages: list[dict[str, str]] = field(default_factory=list)


class PromptLibrary:
    def __init__(self, config: ConfigStore) -> None:
        self._config = config
        self._env = Environment(undefined=StrictUndefined, autoescape=False,  # noqa: S701 - prompts are plain text sent to a model, never rendered as HTML
                                keep_trailing_newline=False)

    def render(self, name: str, **variables: Any) -> RenderedPrompt:
        spec = self._config.prompt(name)
        messages = []
        for role in ("system", "user"):
            if spec.get(role):
                messages.append({"role": role, "content": self._env.from_string(spec[role]).render(**variables).strip()})
        return RenderedPrompt(
            name=spec["name"],
            version=int(spec.get("version", 1)),
            model_role=spec.get("model_role", "reasoning"),
            temperature=float(spec.get("temperature", 0.0)),
            max_tokens=int(spec.get("max_tokens", 1024)),
            response_format=spec.get("response_format", "text"),
            messages=messages,
        )
