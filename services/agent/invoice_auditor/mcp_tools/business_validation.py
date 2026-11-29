"""Business Validation Tool: compares the invoice with the purchase order, vendor and SKU
master data, fetched exclusively through the mock-erp HTTP API.

One Discrepancy is recorded per mismatched field, with both values and the deviation."""

import difflib
import re
import unicodedata
from decimal import Decimal
from typing import Any

from invoice_auditor.container import get_container
from invoice_auditor.domain.enums import Severity, ValidationStatus
from invoice_auditor.domain.models import BusinessValidationResult, Discrepancy, InvoiceFields
from invoice_auditor.domain.recommendation import severity_for_deviation
from invoice_auditor.infrastructure.erp_client import ErpClient

_LEGAL_SUFFIX = re.compile(r"\b(ltd|limited|inc|llc|gmbh|ag|s\.?l\.?|s\.?a\.?|sarl|sas|ab|bv|plc|co)\b\.?")


def _fmt(value: Decimal | None) -> str | None:
    if value is None:
        return None
    text = format(value.normalize(), "f")
    return text


def _normalise_name(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    ascii_name = _LEGAL_SUFFIX.sub(" ", ascii_name)
    return re.sub(r"[^a-z0-9]+", " ", ascii_name).strip()


def name_similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, _normalise_name(a), _normalise_name(b)).ratio()


def _deviation_pct(invoice: Decimal, erp: Decimal) -> Decimal:
    if erp == 0:
        return Decimal("100") if invoice != 0 else Decimal("0")
    return ((invoice - erp) / erp * Decimal("100")).quantize(Decimal("0.0001"))


def _compare(field: str, kind: str, invoice: Decimal | None, erp: Decimal | None, tolerance_pct: float,
             bands: list[dict[str, Any]], *, line: int | None = None, code: str | None = None,
             label: str = "") -> Discrepancy | None:
    if invoice is None or erp is None:
        return None
    deviation = _deviation_pct(Decimal(invoice), Decimal(erp))
    if abs(deviation) <= Decimal(str(tolerance_pct)):
        return None
    return Discrepancy(
        discrepancy_type=kind, field_name=field, line_number=line, item_code=code,
        invoice_value=_fmt(Decimal(invoice)), erp_value=_fmt(Decimal(erp)), deviation_pct=deviation,
        severity=severity_for_deviation(float(abs(deviation)), bands),
        message=f"{label} is {_fmt(Decimal(invoice))} on the invoice but {_fmt(Decimal(erp))} on the PO "
                f"({deviation:+.1f}%)",
    )


def evaluate(fields: InvoiceFields, erp: ErpClient, rules: dict[str, Any]) -> BusinessValidationResult:
    tol = rules.get("erp_tolerances", {})
    bands = rules.get("severity_bands", [])
    found: list[Discrepancy] = []

    if not fields.po_number:
        found.append(Discrepancy(discrepancy_type="po_missing", field_name="po_number", severity=Severity.HIGH,
                                 message="the invoice has no purchase order number, so it cannot be matched to the ERP"))
        return BusinessValidationResult(status=ValidationStatus.FAILED, discrepancies=found,
                                        skipped_reason="no purchase order number")

    po = erp.get_purchase_order(fields.po_number)
    if po is None:
        found.append(Discrepancy(discrepancy_type="po_not_found", field_name="po_number",
                                 invoice_value=fields.po_number, severity=Severity.CRITICAL,
                                 message=f"purchase order {fields.po_number} does not exist in the ERP"))
        return BusinessValidationResult(status=ValidationStatus.FAILED, discrepancies=found,
                                        skipped_reason="purchase order not found")

    vendor = erp.get_vendor(po["vendor_id"])
    snapshot: dict[str, Any] = {"purchase_order": po, "vendor": vendor, "skus": {}}

    if vendor and fields.vendor_name:
        similarity = name_similarity(fields.vendor_name, vendor["vendor_name"])
        if similarity < float(tol.get("vendor_name_min_similarity", 0.85)):
            found.append(Discrepancy(
                discrepancy_type="vendor_mismatch", field_name="vendor_name", severity=Severity.HIGH,
                invoice_value=fields.vendor_name, erp_value=vendor["vendor_name"],
                message=f"vendor on the invoice does not match PO vendor {vendor['vendor_id']} "
                        f"(similarity {similarity:.2f})"))

    if tol.get("currency_must_match", True) and fields.currency and fields.currency != po["currency"]:
        found.append(Discrepancy(discrepancy_type="currency_mismatch", field_name="currency",
                                 severity=Severity.CRITICAL, invoice_value=fields.currency, erp_value=po["currency"],
                                 message=f"invoice is in {fields.currency} but the PO is in {po['currency']}"))

    po_lines = {line["item_code"]: line for line in po["line_items"]}
    matched: set[str] = set()
    for item in fields.line_items:
        if not item.item_code:
            continue
        po_line = po_lines.get(item.item_code)
        if po_line is None:
            sku = erp.get_sku(item.item_code)
            snapshot["skus"][item.item_code] = sku
            found.append(Discrepancy(
                discrepancy_type="unknown_sku" if sku is None else "line_not_on_po",
                field_name=f"line_items[{item.line_number}].item_code", line_number=item.line_number,
                item_code=item.item_code, invoice_value=item.item_code, erp_value=None,
                severity=Severity.CRITICAL if sku is None else Severity.HIGH,
                message=f"item {item.item_code} is not in the SKU master" if sku is None
                else f"item {item.item_code} is not on purchase order {fields.po_number}"))
            continue
        matched.add(item.item_code)
        line_findings = [
            _compare(f"line_items[{item.line_number}].quantity", "quantity_mismatch", item.quantity,
                     Decimal(str(po_line["quantity"])), tol.get("quantity_pct", 0.0), bands,
                     line=item.line_number, code=item.item_code, label=f"quantity of {item.item_code}"),
            _compare(f"line_items[{item.line_number}].unit_price", "unit_price_mismatch", item.unit_price,
                     Decimal(str(po_line["unit_price"])), tol.get("unit_price_pct", 2.0), bands,
                     line=item.line_number, code=item.item_code, label=f"unit price of {item.item_code}"),
        ]
        line_findings = [f for f in line_findings if f]
        if not line_findings:
            total = _compare(f"line_items[{item.line_number}].line_total", "line_total_mismatch", item.line_total,
                             Decimal(str(po_line["line_total"])), tol.get("line_total_pct", 2.0), bands,
                             line=item.line_number, code=item.item_code, label=f"line total of {item.item_code}")
            line_findings = [total] if total else []
        found.extend(line_findings)

    for code, po_line in po_lines.items():
        if code not in matched and code not in {i.item_code for i in fields.line_items}:
            found.append(Discrepancy(discrepancy_type="not_invoiced", field_name="line_items", item_code=code,
                                     erp_value=_fmt(Decimal(str(po_line["quantity"]))), severity=Severity.LOW,
                                     message=f"PO line {code} has not been invoiced (partial delivery?)"))

    net = fields.subtotal_amount
    if net is None and fields.total_amount is not None:
        net = fields.total_amount - (fields.tax_amount or Decimal("0"))
    total_finding = _compare("invoice_net_total", "total_mismatch", net, Decimal(str(po["total_amount"])),
                             tol.get("invoice_total_pct", 2.0), bands, label="net invoice amount")
    if total_finding:
        found.append(total_finding)

    severities = {d.severity for d in found}
    if severities & {Severity.HIGH, Severity.CRITICAL}:
        status = ValidationStatus.FAILED
    elif Severity.MEDIUM in severities:
        status = ValidationStatus.PARTIAL
    else:
        status = ValidationStatus.PASSED
    return BusinessValidationResult(status=status, discrepancies=found, erp_snapshot=snapshot)


def validate_against_erp(fields: dict[str, Any]) -> dict[str, Any]:
    c = get_container()
    return evaluate(InvoiceFields.model_validate(fields), c.erp, c.config.rules).model_dump(mode="json")
