"""Renders an AuditReport. The JSON is the canonical form (also stored in PostgreSQL)."""

import csv
import io
import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from invoice_auditor.domain.models import AuditReport

_env = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(["html", "j2"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


def render_json(report: AuditReport) -> str:
    return json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False)


def render_html(report: AuditReport) -> str:
    return _env.get_template("audit_report.html.j2").render(r=report)


def render_csv(report: AuditReport) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["invoice_number", "severity", "type", "field", "line", "item_code",
                     "invoice_value", "erp_value", "deviation_pct", "message"])
    for d in report.discrepancies:
        writer.writerow([report.invoice.invoice_number, d.severity.value, d.discrepancy_type, d.field_name,
                         d.line_number, d.item_code, d.invoice_value, d.erp_value, d.deviation_pct, d.message])
    for issue in report.validation_issues:
        writer.writerow([report.invoice.invoice_number, issue.severity.value, issue.code, issue.field,
                         "", "", "", "", "", issue.message])
    return buffer.getvalue()
