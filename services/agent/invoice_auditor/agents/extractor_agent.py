"""Extractor Agent (LangGraph): text, tables and key fields from the invoice file.

Persists the complete raw text immediately: OCR is expensive and must never be repeated,
and the raw text is the evidence behind every later decision."""

from typing import Any

from invoice_auditor.agents.base import AgentNode
from invoice_auditor.domain.models import ExtractionResult, RaiFlag


class ExtractorAgent(AgentNode):
    name = "extractor_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        result = self.tools.call("data_harvester", file_path=state["file_path"], file_type=state["file_type"])
        extraction = ExtractionResult.model_validate(result["extraction"])
        self.c.repo.save_extraction(state["invoice_id"], extraction)

        flags = [
            RaiFlag(code="prompt_injection", source=self.name,
                    detail=f"document text addresses the AI system: '{f.excerpt}'").model_dump(mode="json")
            for f in self.c.injection_detector.scan(extraction.raw_text, source="document")
        ]
        return {
            "extraction": {"method": extraction.method, "page_count": extraction.page_count,
                           "warnings": extraction.warnings, "raw_text": extraction.raw_text},
            "detected_language": result["language"],
            "fields": result["fields"],
            "rai_flags": flags,
            "_detail": f"{extraction.method}, {len(extraction.raw_text)} chars, language {result['language']}",
        }
