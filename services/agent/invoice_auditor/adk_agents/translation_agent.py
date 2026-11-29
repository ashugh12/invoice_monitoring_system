"""Translation Agent (Google ADK).

A custom ADK agent: it decides whether translation is needed, calls the Lang-Bridge tool
over MCP, and re-scans the English output for embedded instructions (an injection written in
another language only becomes visible after translation). Served over A2A.

Input  (A2A message text, JSON): {"invoice_id", "text", "segments", "source_language"}
Output (A2A artifact text, JSON): {"translation": TranslationResult, "rai_flags": [RaiFlag]}
"""

import json
from collections.abc import AsyncGenerator

from google.adk.agents import BaseAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event
from google.genai import types

from invoice_auditor.container import get_container
from invoice_auditor.domain.models import RaiFlag
from invoice_auditor.mcp_tools.client import tools_for
from invoice_auditor.observability import tracing

AGENT_NAME = "translation_agent"


def _user_text(ctx: InvocationContext) -> str:
    return "".join(p.text or "" for p in (ctx.user_content.parts if ctx.user_content else []))


class TranslationAgent(BaseAgent):
    @tracing.observe(name="translation_agent (adk)", as_type="agent", capture_input=False)
    async def _translate(self, payload: dict) -> dict:
        tools = tools_for(AGENT_NAME)
        translation = await tools.acall("lang_bridge", text=payload["text"], segments=payload.get("segments") or [],
                                        source_language=payload.get("source_language"))
        flags = []
        if translation.get("method") != "not_required":
            for finding in get_container().injection_detector.scan(translation["translated_text"], source="translation"):
                flags.append(RaiFlag(code="prompt_injection", source=AGENT_NAME,
                                     detail=f"translated text contains model instructions: '{finding.excerpt}'"
                                     ).model_dump(mode="json"))
        return {"translation": translation, "rai_flags": flags}

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        result = await self._translate(json.loads(_user_text(ctx)))
        yield Event(author=self.name, invocation_id=ctx.invocation_id,
                    content=types.Content(role="model", parts=[types.Part(text=json.dumps(result))]))


def build_translation_agent() -> TranslationAgent:
    spec = get_container().config.agents[AGENT_NAME]
    return TranslationAgent(name=AGENT_NAME, description=spec["persona"])
