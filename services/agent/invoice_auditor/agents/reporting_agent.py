"""LangGraph proxy for the Reporting Agent, which is implemented with Google ADK.

Invokes the ADK agent over A2A (fallback: the Insight Reporter tool over MCP), then
persists the outcome. PostgreSQL is the system of record; JSON/HTML/CSV files are copies."""

from typing import Any

from invoice_auditor.a2a_protocol.client import A2AAgentClient, A2ACallError
from invoice_auditor.agents.base import AgentNode
from invoice_auditor.domain.models import AuditReport, RaiFlag
from invoice_auditor.reporting.renderers import render_csv, render_html, render_json


def unique_flags(flags: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen, result = set(), []
    for flag in flags:
        key = (flag.get("code"), flag.get("detail"))
        if key not in seen:
            seen.add(key)
            result.append(flag)
    return result


class ReportingAgentProxy(AgentNode):
    name = "reporting_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        invoice_id = state["invoice_id"]
        flags = unique_flags(state.get("rai_flags", []))
        payload = {
            "invoice_id": invoice_id,
            "run_number": self.c.repo.next_run_number(invoice_id),
            "trigger": state.get("trigger", "initial"),
            "fields": state["fields"],
            "data_validation": state["data_validation"],
            "business_validation": state["business_validation"],
            "translation": state.get("translation"),
            "rai_flags": flags,
        }
        settings = self.c.settings
        client = A2AAgentClient(f"{settings.public_base_url.rstrip('/')}/a2a/reporting/",
                                token=settings.a2a_shared_token.get_secret_value(), agent=self.name)
        try:
            report_data, transport = client.send(payload)["report"], "a2a"
        except A2ACallError:
            report_data, transport = self.tools.call("insight_reporter", **payload), "mcp_fallback"

        report = AuditReport.model_validate(report_data)
        html = render_html(report)
        folder = report.invoice.invoice_number or invoice_id
        report_dir = self.c.files.write_report(folder, report.run_number, {
            "report.json": render_json(report), "report.html": html, "discrepancies.csv": render_csv(report),
        })
        self.c.repo.set_rai_flags(invoice_id, [RaiFlag.model_validate(f) for f in flags])
        run_id = self.c.repo.save_run(report, html=html, report_dir=str(report_dir))
        return {
            "report": report.model_dump(mode="json"),
            "run_number": report.run_number,
            "run_id": run_id,
            "_transport": transport,
            "_detail": f"run {report.run_number}: {report.recommendation.value} (summary: {report.summary_source})",
        }
