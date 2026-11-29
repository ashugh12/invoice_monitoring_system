"""DataCompletenessChecker Tool: required fields, formats and the invoice's own arithmetic,
driven entirely by configs/rules.yaml."""

import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from invoice_auditor.container import get_container
from invoice_auditor.domain.enums import Severity, ValidationStatus
from invoice_auditor.domain.models import DataValidationResult, InvoiceFields, ValidationIssue


def _issue(code: str, field: str, message: str, severity: Severity) -> ValidationIssue:
    return ValidationIssue(code=code, field=field, message=message, severity=severity)


def evaluate(fields: InvoiceFields, rules: dict[str, Any], *, today: date | None = None) -> DataValidationResult:
    today = today or date.today()
    issues: list[ValidationIssue] = []
    missing: list[str] = []
    required = rules.get("required_fields", {})

    for name in required.get("header", []):
        if getattr(fields, name, None) in (None, ""):
            missing.append(name)
            issues.append(_issue("missing_field", name, f"required field '{name}' is missing", Severity.HIGH))
    if not fields.line_items:
        missing.append("line_items")
        issues.append(_issue("missing_field", "line_items", "no line items could be read", Severity.HIGH))
    for item in fields.line_items:
        for name in required.get("line_item", []):
            if getattr(item, name, None) in (None, ""):
                missing.append(f"line_items[{item.line_number}].{name}")
                issues.append(_issue("missing_field", f"line_items[{item.line_number}].{name}",
                                     f"line {item.line_number}: '{name}' is missing", Severity.MEDIUM))

    formats = rules.get("field_formats", {})
    allowed = formats.get("currency", {}).get("allowed")
    if fields.currency and allowed and fields.currency not in allowed:
        issues.append(_issue("invalid_format", "currency", f"currency {fields.currency} is not accepted", Severity.HIGH))
    pattern = formats.get("invoice_number", {}).get("pattern")
    if fields.invoice_number and pattern and not re.match(pattern, fields.invoice_number):
        issues.append(_issue("invalid_format", "invoice_number",
                             f"invoice number '{fields.invoice_number}' has an unexpected format", Severity.MEDIUM))
    date_rules = formats.get("invoice_date", {})
    if fields.invoice_date:
        if fields.invoice_date > today + timedelta(days=int(date_rules.get("max_future_days", 1))):
            issues.append(_issue("future_date", "invoice_date", f"invoice date {fields.invoice_date} is in the future",
                                 Severity.HIGH))
        elif fields.invoice_date < today - timedelta(days=int(date_rules.get("max_age_days", 365))):
            issues.append(_issue("stale_invoice", "invoice_date", f"invoice date {fields.invoice_date} is unusually old",
                                 Severity.MEDIUM))
    if fields.due_date and fields.invoice_date and fields.due_date < fields.invoice_date:
        issues.append(_issue("inconsistent_dates", "due_date", "due date is before the invoice date", Severity.MEDIUM))

    issues.extend(_arithmetic(fields, rules.get("arithmetic", {})))

    if any(i.severity in (Severity.HIGH, Severity.CRITICAL) for i in issues):
        status = ValidationStatus.FAILED
    elif issues:
        status = ValidationStatus.PARTIAL
    else:
        status = ValidationStatus.PASSED
    return DataValidationResult(status=status, missing_fields=missing, issues=issues)


def _arithmetic(fields: InvoiceFields, tol: dict[str, Any]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    line_tol = Decimal(str(tol.get("line_total_tolerance", 0.02)))
    for item in fields.line_items:
        if None not in (item.quantity, item.unit_price, item.line_total):
            expected = (item.quantity * item.unit_price).quantize(Decimal("0.01"))
            if abs(expected - item.line_total) > line_tol:
                issues.append(_issue("line_total_mismatch", f"line_items[{item.line_number}].line_total",
                                     f"line {item.line_number} ({item.item_code}): {item.quantity} x {item.unit_price} = "
                                     f"{expected}, but the invoice states {item.line_total}", Severity.HIGH))

    totals = [i.line_total for i in fields.line_items if i.line_total is not None]
    lines_sum = sum(totals, Decimal("0")) if totals and len(totals) == len(fields.line_items) else None
    base = fields.subtotal_amount
    if lines_sum is not None and base is not None and abs(lines_sum - base) > Decimal(str(tol.get("subtotal_tolerance", 0.05))):
        issues.append(_issue("subtotal_mismatch", "subtotal_amount",
                             f"line totals add up to {lines_sum}, but the subtotal is {base}", Severity.HIGH))
    if base is None and lines_sum is not None and fields.tax_amount is None and fields.total_amount is not None:
        base = lines_sum  # invoices without tax: lines should add up to the total
    tax = fields.tax_amount or Decimal("0")
    total_tol = Decimal(str(tol.get("total_tolerance", 0.05)))
    if base is not None and fields.total_amount is not None and abs(base + tax - fields.total_amount) > total_tol:
        issues.append(_issue("total_mismatch", "total_amount",
                             f"subtotal {base} + tax {tax} = {base + tax}, but the total is {fields.total_amount}",
                             Severity.HIGH))
    if fields.tax_rate is not None and fields.tax_amount is not None and base is not None:
        expected_tax = (base * fields.tax_rate / Decimal("100")).quantize(Decimal("0.01"))
        if abs(expected_tax - fields.tax_amount) > Decimal(str(tol.get("tax_tolerance", 0.05))):
            issues.append(_issue("tax_mismatch", "tax_amount",
                                 f"{fields.tax_rate}% of {base} is {expected_tax}, but the invoice states "
                                 f"{fields.tax_amount}", Severity.HIGH))
    return issues


def check_completeness(fields: dict[str, Any]) -> dict[str, Any]:
    rules = get_container().config.rules
    return evaluate(InvoiceFields.model_validate(fields), rules).model_dump(mode="json")
