"""Turns what PostgreSQL holds about an invoice into indexable chunks.

Three source types are indexed so retrieval can target the right evidence:
    invoice_fields  - one structured summary (header + every line item), precise for facts
    invoice_text    - the English text (translated when needed)
    invoice_original- the original-language text, for non-English invoices
    report          - the latest audit outcome: recommendation, reasons, discrepancies
"""

from typing import Any

from invoice_auditor.domain.models import InvoiceFields


def chunk_text(text: str, *, max_chars: int, overlap: int) -> list[str]:
    paragraphs = [p.strip() for p in (text or "").replace("\r", "").split("\n") if p.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        if current and len(current) + len(paragraph) + 1 > max_chars:
            chunks.append(current)
            current = current[-overlap:] if overlap else ""
        current = f"{current}\n{paragraph}".strip()
        while len(current) > max_chars:
            chunks.append(current[:max_chars])
            current = current[max_chars - overlap:]
    if current:
        chunks.append(current)
    return chunks


def fields_summary(fields: InvoiceFields) -> str:
    lines = [
        f"Invoice {fields.invoice_number or 'unknown'} from vendor {fields.vendor_name or 'unknown'}.",
        f"Purchase order: {fields.po_number or 'not stated'}. Invoice date: {fields.invoice_date or 'unknown'}. "
        f"Due date: {fields.due_date or 'not stated'}. Currency: {fields.currency or 'unknown'}.",
        f"Subtotal: {fields.subtotal_amount}. Tax rate: {fields.tax_rate}%. Tax amount: {fields.tax_amount}. "
        f"Total amount: {fields.total_amount} {fields.currency or ''}.",
    ]
    for item in fields.line_items:
        lines.append(
            f"Line {item.line_number}: item {item.item_code} - {item.description}; quantity {item.quantity}; "
            f"unit price {item.unit_price}; line total {item.line_total}."
        )
    return "\n".join(lines)


def report_summary(run: dict[str, Any] | None) -> str:
    if not run:
        return ""
    report = run.get("report_json") or {}
    lines = [
        f"Audit report run {run.get('run_number')}: recommendation {str(run.get('recommendation')).upper()}.",
        f"Validation status: {report.get('validation_status')}.",
        "Reasons: " + "; ".join(report.get("recommendation_reasons", [])),
    ]
    if report.get("missing_fields"):
        lines.append("Missing fields: " + ", ".join(report["missing_fields"]))
    if report.get("translation_confidence") is not None:
        lines.append(f"Translation confidence: {report['translation_confidence']} ({report.get('translation_method')}).")
    for d in report.get("discrepancies", []):
        lines.append(
            f"Discrepancy ({d['severity']}) {d['discrepancy_type']} on {d['field_name']}: invoice value "
            f"{d.get('invoice_value')} vs ERP value {d.get('erp_value')}, deviation {d.get('deviation_pct')}%. "
            f"{d.get('message', '')}"
        )
    for issue in report.get("validation_issues", []):
        lines.append(f"Validation issue ({issue['severity']}) on {issue['field']}: {issue['message']}")
    for flag in report.get("rai_flags", []):
        lines.append(f"Responsible-AI flag {flag['code']}: {flag['detail']}")
    if run.get("summary"):
        lines.append("Summary: " + run["summary"])
    return "\n".join(lines)


def build_chunks(material: dict[str, Any], *, max_chars: int, overlap: int) -> list[dict[str, Any]]:
    invoice = material["invoice"]
    fields: InvoiceFields = material["fields"]
    vendor = fields.vendor_name or invoice.get("vendor_name") or ""
    language = invoice.get("source_language") or "en"
    base = {
        "invoice_id": str(invoice["invoice_id"]),
        "invoice_number": fields.invoice_number,
        "vendor": vendor,
        "vendor_key": vendor.strip().lower(),
        "language": language,
        "run_number": (material.get("latest_run") or {}).get("run_number"),
    }
    sources: list[tuple[str, list[str]]] = [("invoice_fields", [fields_summary(fields)])]
    english = invoice.get("translated_text") or invoice.get("raw_extracted_text") or ""
    sources.append(("invoice_text", chunk_text(english, max_chars=max_chars, overlap=overlap)))
    if language != "en" and invoice.get("raw_extracted_text"):
        sources.append(("invoice_original", chunk_text(invoice["raw_extracted_text"], max_chars=max_chars,
                                                       overlap=overlap)))
    if summary := report_summary(material.get("latest_run")):
        sources.append(("report", chunk_text(summary, max_chars=max_chars, overlap=overlap)))

    chunks: list[dict[str, Any]] = []
    for source_type, texts in sources:
        for index, text in enumerate(texts):
            header = f"[{source_type} | invoice {fields.invoice_number} | {vendor}]"
            chunks.append({**base, "source_type": source_type, "chunk_index": index, "chunk_text": f"{header}\n{text}"})
    return chunks
