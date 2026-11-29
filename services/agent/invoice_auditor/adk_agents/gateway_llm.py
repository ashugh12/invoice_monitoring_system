"""ADK model adapter that routes ADK LlmAgent calls through the shared LLM gateway, so ADK
agents get the same caching, model routing (Ollama or Bedrock), fallbacks, tracing and metrics as everything
else (one gateway for all LLM traffic)."""

import asyncio
from collections.abc import AsyncGenerator

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from invoice_auditor.container import get_container


def _text(content: object) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    parts = getattr(content, "parts", None) or []
    return "".join(getattr(p, "text", "") or "" for p in parts)


class GatewayLlm(BaseLlm):
    """`model` is a model role from settings: reasoning | rag | translation."""

    max_tokens: int = 400
    temperature: float = 0.2

    @classmethod
    def supported_models(cls) -> list[str]:
        return [r"reasoning", r"rag", r"translation"]

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False
                                     ) -> AsyncGenerator[LlmResponse, None]:
        messages = []
        if llm_request.config and llm_request.config.system_instruction:
            messages.append({"role": "system", "content": _text(llm_request.config.system_instruction)})
        for content in llm_request.contents:
            text = _text(content)
            if text:
                messages.append({"role": "assistant" if content.role == "model" else "user", "content": text})
        gateway = get_container().gateway
        result = await asyncio.to_thread(
            gateway.complete_messages, messages, model_role=self.model, temperature=self.temperature,
            max_tokens=self.max_tokens, prompt_name="adk:report_narrative@v2",
        )
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=result.text)]))
