"""LangGraph proxy for the Translation Agent, which is implemented with Google ADK.

Invokes the ADK agent over A2A. If the A2A call fails, falls back to calling the Lang-Bridge
tool over MCP directly, so translation is never a single point of failure. Then refines the
structured fields with the English text and persists translation + fields + line items."""

from typing import Any

from invoice_auditor.a2a_protocol.client import A2AAgentClient, A2ACallError
from invoice_auditor.agents.base import AgentNode
from invoice_auditor.domain.models import InvoiceFields, TranslationResult


class TranslationAgentProxy(AgentNode):
    name = "translation_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        fields = InvoiceFields.model_validate(state["fields"])
        language = state.get("detected_language")
        payload = {
            "invoice_id": state["invoice_id"],
            "text": state["extraction"]["raw_text"],
            "segments": [item.description_original or "" for item in fields.line_items],
            "source_language": language,
        }
        settings = self.c.settings
        client = A2AAgentClient(f"{settings.public_base_url.rstrip('/')}/a2a/translation/",
                                token=settings.a2a_shared_token.get_secret_value(), agent=self.name)
        try:
            result, transport = client.send(payload), "a2a"
        except A2ACallError:
            translation = self.tools.call("lang_bridge", text=payload["text"], segments=payload["segments"],
                                          source_language=language)
            result, transport = {"translation": translation, "rai_flags": []}, "mcp_fallback"

        translation = TranslationResult.model_validate(result["translation"])
        for item, english in zip(fields.line_items, translation.translated_segments, strict=False):
            item.description = english or item.description_original
        if translation.method.value != "not_required":
            # numbers keep their original format in the translation, so parse with the source locale
            english_fields = self.c.field_parser.parse(translation.translated_text, None, language)
            fields = self.c.field_parser.merge_missing(fields, english_fields)

        self.c.repo.save_translation_and_fields(state["invoice_id"], translation, fields)
        return {
            "translation": translation.model_dump(mode="json"),
            "fields": fields.model_dump(mode="json"),
            "rai_flags": result.get("rai_flags", []),
            "_transport": transport,
            "_detail": f"{translation.source_language} -> en via {translation.method.value}, "
                       f"confidence {translation.confidence:.2f}",
        }
