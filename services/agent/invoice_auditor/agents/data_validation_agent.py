"""Invoice Data Validation Agent (LangGraph): completeness, formats and arithmetic per rules.yaml."""

import json
from typing import Any

from invoice_auditor.agents.base import AgentNode
from invoice_auditor.domain.models import DataValidationResult


class DataValidationAgent(AgentNode):
    name = "data_validation_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        result = DataValidationResult.model_validate(
            self.tools.call("data_completeness_checker", fields=state["fields"]))
        if result.issues:
            result.note = self.llm_note("data_validation_note", {
                "invoice_number": state["fields"].get("invoice_number"),
                "vendor_name": state["fields"].get("vendor_name"),
                "missing_fields": ", ".join(result.missing_fields) or "none",
                "issues_json": json.dumps([i.model_dump(mode="json") for i in result.issues]),
            })
        return {"data_validation": result.model_dump(mode="json"),
                "_detail": f"{result.status.value}, {len(result.issues)} issue(s)"}
