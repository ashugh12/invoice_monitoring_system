"""Reporting Agent (Google ADK).

Custom ADK agent with an LlmAgent sub-agent:
  1. calls the Insight Reporter tool over MCP -> report + rule-based recommendation
  2. asks the `report_narrator` LlmAgent (Qwen2.5 on Ollama via the LLM gateway) for an executive
     summary written from the report facts
  3. applies an output guardrail: the narrative may never contradict the recommendation

Input  (A2A message text, JSON): arguments of the insight_reporter tool
Output (A2A artifact text, JSON): {"report": AuditReport}
"""

import json
import re
from collections.abc import AsyncGenerator
from typing import Any

from google.adk.agents import BaseAgent, LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.events import Event, EventActions
from google.adk.models.llm_request import LlmRequest
from google.genai import types

from invoice_auditor.adk_agents.gateway_llm import GatewayLlm
from invoice_auditor.container import get_container
from invoice_auditor.mcp_tools.client import tools_for
from invoice_auditor.observability import metrics, tracing

AGENT_NAME = "reporting_agent"
_APPROVE_CLAIM = re.compile(r"\b(recommend(ed|s)?\s+(for\s+)?approv\w*|should\s+be\s+approved|approve\s+(this|the)\s+invoice)\b", re.I)


def _narrator_instruction(ctx: ReadonlyContext) -> str:
    prompt = get_container().prompts.render(
        "report_narrative",
        recommendation=ctx.state.get("recommendation", "review"),
        facts_json=ctx.state.get("audit_facts", "{}"),
    )
    return prompt.messages[0]["content"]


def _focus_request(callback_context: CallbackContext, llm_request: LlmRequest) -> None:
    """The facts live in the instruction; drop the raw A2A payload from the model input."""
    llm_request.contents = [types.Content(role="user", parts=[types.Part(text="Write the executive summary.")])]
    return None


def narrative_is_consistent(narrative: str, recommendation: str) -> bool:
    if not narrative.strip():
        return False
    if recommendation != "approve" and _APPROVE_CLAIM.search(narrative):
        return False
    return recommendation[:5] in narrative.lower()  # approv / revie / rejec


def _facts(report: dict[str, Any]) -> dict[str, Any]:
    inv = report["invoice"]
    return {
        "invoice_number": inv.get("invoice_number"), "vendor": inv.get("vendor_name"), "po_number": inv.get("po_number"),
        "total": inv.get("total_amount"), "currency": inv.get("currency"),
        "recommendation": report["recommendation"], "reasons": report["recommendation_reasons"],
        "missing_fields": report["missing_fields"],
        "discrepancies": [d["message"] for d in report["discrepancies"] if d["severity"] != "low"][:6],
        "data_issues": [i["message"] for i in report["validation_issues"]][:6],
        "source_language": report.get("source_language"),
        "translation_confidence": report.get("translation_confidence"),
        "rai_flags": [f["detail"] for f in report.get("rai_flags", [])],
    }


class ReportingAgent(BaseAgent):
    narrator: LlmAgent

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        payload = json.loads("".join(p.text or "" for p in ctx.user_content.parts))
        report = await tools_for(AGENT_NAME).acall("insight_reporter", **payload)
        report["summary_source"] = "template"

        if get_container().gateway.available:
            yield Event(author=self.name, invocation_id=ctx.invocation_id, actions=EventActions(state_delta={
                "audit_facts": json.dumps(_facts(report), default=str), "recommendation": report["recommendation"],
            }))
            narrative = ""
            async for event in self.narrator.run_async(ctx):
                if event.is_final_response() and event.content and event.content.parts:
                    narrative = "".join(p.text or "" for p in event.content.parts).strip()
            if narrative_is_consistent(narrative, report["recommendation"]):
                report["summary"], report["summary_source"] = narrative, "llm"
            else:
                metrics.GUARDRAIL_EVENTS.labels(guardrail="narrative_consistency", action="replaced").inc()
                tracing.update_span(level="WARNING", status_message="narrative rejected by consistency guardrail")

        yield Event(author=self.name, invocation_id=ctx.invocation_id,
                    content=types.Content(role="model", parts=[types.Part(text=json.dumps({"report": report}))]))


def build_reporting_agent() -> ReportingAgent:
    spec = get_container().config.agents[AGENT_NAME]
    narrator = LlmAgent(
        name="report_narrator",
        model=GatewayLlm(model=spec.get("model_role", "reasoning")),
        instruction=_narrator_instruction,
        include_contents="none",
        before_model_callback=_focus_request,
        description="Writes the executive summary of an audit report.",
    )
    return ReportingAgent(name=AGENT_NAME, description=spec["persona"], narrator=narrator, sub_agents=[narrator])
