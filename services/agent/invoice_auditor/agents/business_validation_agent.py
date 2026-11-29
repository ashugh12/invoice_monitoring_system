"""Business Validation Agent (LangGraph): invoice vs ERP purchase order, via the mock-erp API."""

import json
from typing import Any

from invoice_auditor.agents.base import AgentNode
from invoice_auditor.domain.models import BusinessValidationResult


class BusinessValidationAgent(AgentNode):
    name = "business_validation_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        result = BusinessValidationResult.model_validate(
            self.tools.call("business_validation", fields=state["fields"]))
        material = [d for d in result.discrepancies if d.severity.value not in ("info", "low")]
        if material:
            result.note = self.llm_note("business_validation_note", {
                "invoice_number": state["fields"].get("invoice_number"),
                "po_number": state["fields"].get("po_number"),
                "discrepancies_json": json.dumps([d.model_dump(mode="json") for d in material]),
            })
        return {"business_validation": result.model_dump(mode="json"),
                "_detail": f"{result.status.value}, {len(result.discrepancies)} discrepancy(ies)"}
