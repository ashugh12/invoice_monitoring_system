"""Applies human corrections on top of the extracted values (read-time overlay).

Corrections are stored append-only in audit.human_feedback; the extracted values in
invoice_audit / invoice_line_items are never modified. Revalidation uses the overlay.
"""

import re
from typing import Any

from invoice_auditor.domain.models import InvoiceFields
from invoice_auditor.extraction.normalizers import parse_amount, parse_date

CORRECTABLE_HEADER = {
    "invoice_number": "identifier", "vendor_name": "text", "po_number": "identifier", "currency": "currency",
    "invoice_date": "date", "due_date": "date",
    "subtotal_amount": "amount", "tax_rate": "amount", "tax_amount": "amount", "total_amount": "amount",
}
CORRECTABLE_LINE = {"item_code": "identifier", "description": "text", "quantity": "amount", "unit_price": "amount",
                    "line_total": "amount"}
_LINE_FIELD = re.compile(r"^line_items\[(\d+)\]\.(\w+)$")


class CorrectionError(ValueError):
    pass


def _convert(kind: str, raw: str | None) -> Any:
    if raw is None or str(raw).strip() == "":
        return None
    value = str(raw).strip()
    if kind == "amount":
        parsed = parse_amount(value)
        if parsed is None:
            raise CorrectionError(f"'{value}' is not a number")
        return parsed
    if kind == "date":
        parsed = parse_date(value)
        if parsed is None:
            raise CorrectionError(f"'{value}' is not a date (use YYYY-MM-DD)")
        return parsed
    if kind == "currency":
        if not re.fullmatch(r"[A-Za-z]{3}", value):
            raise CorrectionError("currency must be a 3-letter ISO code")
        return value.upper()
    if kind == "identifier":
        return value.upper()
    return value


def validate_field_name(field_name: str, fields: InvoiceFields) -> tuple[str, int | None, str]:
    """Return (kind, line_number, attribute) or raise CorrectionError."""
    if field_name in CORRECTABLE_HEADER:
        return CORRECTABLE_HEADER[field_name], None, field_name
    match = _LINE_FIELD.match(field_name)
    if match and match.group(2) in CORRECTABLE_LINE:
        line = int(match.group(1))
        if not any(i.line_number == line for i in fields.line_items):
            raise CorrectionError(f"invoice has no line {line}")
        return CORRECTABLE_LINE[match.group(2)], line, match.group(2)
    raise CorrectionError(f"field '{field_name}' cannot be corrected")


def current_value(fields: InvoiceFields, field_name: str) -> str | None:
    _, line, attribute = validate_field_name(field_name, fields)
    target: Any = fields if line is None else next(i for i in fields.line_items if i.line_number == line)
    value = getattr(target, attribute)
    return None if value is None else str(value)


def apply_corrections(fields: InvoiceFields, corrections: list[dict[str, Any]]) -> InvoiceFields:
    effective = fields.model_copy(deep=True)
    for correction in corrections:
        kind, line, attribute = validate_field_name(correction["field_name"], effective)
        value = _convert(kind, correction["corrected_value"])
        target: Any = effective if line is None else next(i for i in effective.line_items if i.line_number == line)
        setattr(target, attribute, value)
    return effective
