from datetime import date
from decimal import Decimal

from invoice_auditor.domain.enums import Recommendation, Severity, ValidationStatus
from invoice_auditor.domain.models import InvoiceFields, LineItem, RaiFlag
from invoice_auditor.domain.recommendation import decide, severity_for_deviation
from invoice_auditor.mcp_tools.business_validation import evaluate as evaluate_business
from invoice_auditor.mcp_tools.business_validation import name_similarity
from invoice_auditor.mcp_tools.data_completeness_checker import evaluate as evaluate_data


def invoice(**overrides) -> InvoiceFields:
    base = dict(
        invoice_number="INV-1", invoice_date=date(2026, 10, 5), vendor_name="Global Freight Solutions Ltd",
        po_number="PO-1001", currency="USD", subtotal_amount=Decimal("4945.00"), tax_rate=Decimal("0"),
        tax_amount=Decimal("0"), total_amount=Decimal("4945.00"),
        line_items=[
            LineItem(line_number=1, item_code="FRT-1001", description="Ocean freight", quantity=Decimal("2"),
                     unit_price=Decimal("2450"), line_total=Decimal("4900.00")),
            LineItem(line_number=2, item_code="DOC-1001", description="Docs", quantity=Decimal("1"),
                     unit_price=Decimal("45"), line_total=Decimal("45.00")),
        ],
    )
    base.update(overrides)
    return InvoiceFields(**base)


class FakeErp:
    po = {"po_number": "PO-1001", "vendor_id": "V001", "currency": "USD", "total_amount": "4945.00",
          "line_items": [{"item_code": "FRT-1001", "quantity": "2", "unit_price": "2450", "line_total": "4900"},
                         {"item_code": "DOC-1001", "quantity": "1", "unit_price": "45", "line_total": "45"}]}

    def get_purchase_order(self, number):
        return self.po if number == "PO-1001" else None

    def get_vendor(self, vendor_id):
        return {"vendor_id": "V001", "vendor_name": "Global Freight Solutions Ltd"}

    def get_sku(self, code):
        return None if code == "XXX-1" else {"sku_code": code}


def test_complete_consistent_invoice_passes(config):
    result = evaluate_data(invoice(), config.rules, today=date(2026, 11, 1))
    assert result.status is ValidationStatus.PASSED and not result.issues


def test_missing_fields_and_arithmetic_errors_are_reported(config):
    bad = invoice(po_number=None, total_amount=Decimal("5000.00"))
    bad.line_items[0].line_total = Decimal("4990.00")
    result = evaluate_data(bad, config.rules, today=date(2026, 11, 1))
    codes = {i.code for i in result.issues}
    assert "po_number" in result.missing_fields
    assert {"line_total_mismatch", "subtotal_mismatch", "total_mismatch"} <= codes
    assert result.status is ValidationStatus.FAILED


def test_matching_invoice_has_no_discrepancies(config):
    result = evaluate_business(invoice(), FakeErp(), config.rules)
    assert result.status is ValidationStatus.PASSED and result.discrepancies == []


def test_price_and_quantity_deviations_get_banded_severity(config):
    fields = invoice()
    fields.line_items[0].unit_price = Decimal("2695")  # +10 %
    fields.line_items[1].quantity = Decimal("2")  # +100 %
    result = evaluate_business(fields, FakeErp(), config.rules)
    by_type = {d.discrepancy_type: d for d in result.discrepancies}
    assert by_type["unit_price_mismatch"].severity is Severity.HIGH
    assert by_type["unit_price_mismatch"].deviation_pct == Decimal("10.0000")
    assert by_type["quantity_mismatch"].severity is Severity.CRITICAL
    assert by_type["quantity_mismatch"].invoice_value == "2" and by_type["quantity_mismatch"].erp_value == "1"


def test_unknown_po_and_unknown_sku_are_critical(config):
    assert evaluate_business(invoice(po_number="PO-404"), FakeErp(), config.rules).discrepancies[0].severity \
        is Severity.CRITICAL
    fields = invoice()
    fields.line_items.append(LineItem(line_number=3, item_code="XXX-1", quantity=Decimal("1"),
                                      unit_price=Decimal("1"), line_total=Decimal("1")))
    types = {d.discrepancy_type for d in evaluate_business(fields, FakeErp(), config.rules).discrepancies}
    assert "unknown_sku" in types


def test_vendor_names_are_compared_after_normalisation():
    assert name_similarity("Spedition Múller GmbH", "Spedition Müller GmbH") == 1.0  # OCR accent noise
    assert name_similarity("Acme Corp", "Global Freight Solutions Ltd") < 0.5


def test_severity_bands(config):
    bands = config.rules["severity_bands"]
    assert severity_for_deviation(3, bands) is Severity.MEDIUM
    assert severity_for_deviation(10, bands) is Severity.HIGH
    assert severity_for_deviation(30, bands) is Severity.CRITICAL


def test_recommendation_policy(config):
    policy = config.rules["recommendation"]
    assert decide(policy=policy, missing_fields=[], issues=[], discrepancies=[], translation_confidence=0.95,
                  rai_flags=[])[0] is Recommendation.APPROVE
    rec, reasons = decide(policy=policy, missing_fields=[], issues=[], discrepancies=[], translation_confidence=0.6,
                          rai_flags=[])
    assert rec is Recommendation.REVIEW and "translation confidence" in reasons[0]
    flag = RaiFlag(code="prompt_injection", source="t", detail="x")
    assert decide(policy=policy, missing_fields=[], issues=[], discrepancies=[], translation_confidence=None,
                  rai_flags=[flag])[0] is Recommendation.REVIEW
