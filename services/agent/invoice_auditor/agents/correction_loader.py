"""Entry node of the revalidation graph: the extracted values overlaid with the latest
human corrections (the originals stay untouched in the database)."""

from typing import Any

from invoice_auditor.agents.base import AgentNode
from invoice_auditor.domain.corrections import apply_corrections
from invoice_auditor.domain.enums import TranslationMethod
from invoice_auditor.domain.models import TranslationResult


class CorrectionLoader(AgentNode):
    name = "human_review_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        invoice_id = state["invoice_id"]
        row = self.c.repo.get_invoice(invoice_id)
        corrections = self.c.repo.latest_corrections(invoice_id)
        fields = apply_corrections(self.c.repo.load_fields(invoice_id), corrections)
        translation = None
        if row.get("translation_method"):
            translation = TranslationResult(
                source_language=row.get("source_language") or "en",
                translated_text=row.get("translated_text") or "",
                confidence=float(row.get("translation_confidence") or 0),
                method=TranslationMethod(row["translation_method"]),
            ).model_dump(mode="json")
        return {
            "fields": fields.model_dump(mode="json"),
            "translation": translation,
            "rai_flags": [f.model_dump(mode="json") for f in self.c.repo.rai_flags(invoice_id)],
            "_detail": f"{len(corrections)} correction(s) applied",
        }
