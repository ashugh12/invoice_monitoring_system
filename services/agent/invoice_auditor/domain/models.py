"""Pydantic models for everything that crosses an agent or tool boundary.

Money is Decimal end-to-end (NUMERIC in PostgreSQL). When a model is placed in LangGraph
state or sent over MCP/A2A it is dumped with mode="json", which renders Decimals as strings
so no precision is lost on the way.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from invoice_auditor.domain.enums import Recommendation, Severity, TranslationMethod, ValidationStatus


class LineItem(BaseModel):
    line_number: int
    item_code: str | None = None
    description: str | None = None
    description_original: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    line_total: Decimal | None = None


class InvoiceFields(BaseModel):
    """Structured invoice data. Any field may be None: the schema says what is possible,
    the validation rules say what is required."""

    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    vendor_name: str | None = None
    po_number: str | None = None
    currency: str | None = None
    subtotal_amount: Decimal | None = None
    tax_rate: Decimal | None = None  # percent, e.g. 21.0
    tax_amount: Decimal | None = None
    total_amount: Decimal | None = None
    line_items: list[LineItem] = Field(default_factory=list)
    extras: dict[str, Any] = Field(default_factory=dict)  # stored as JSONB


class ExtractionResult(BaseModel):
    raw_text: str
    method: str  # pdfplumber | docx | tesseract | pdf_ocr
    page_count: int = 1
    tables: list[list[list[str]]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TranslationResult(BaseModel):
    source_language: str
    translated_text: str
    translated_segments: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    method: TranslationMethod
    cached: bool = False


class ValidationIssue(BaseModel):
    code: str
    field: str
    message: str
    severity: Severity


class DataValidationResult(BaseModel):
    status: ValidationStatus
    missing_fields: list[str] = Field(default_factory=list)
    issues: list[ValidationIssue] = Field(default_factory=list)
    note: str | None = None


class Discrepancy(BaseModel):
    discrepancy_type: str
    field_name: str
    severity: Severity
    message: str
    line_number: int | None = None
    item_code: str | None = None
    invoice_value: str | None = None
    erp_value: str | None = None
    deviation_pct: Decimal | None = None


class BusinessValidationResult(BaseModel):
    status: ValidationStatus
    discrepancies: list[Discrepancy] = Field(default_factory=list)
    erp_snapshot: dict[str, Any] = Field(default_factory=dict)
    skipped_reason: str | None = None
    note: str | None = None


class RaiFlag(BaseModel):
    code: str  # prompt_injection | pii_detected | ...
    source: str  # which agent raised it
    detail: str
    severity: Severity = Severity.HIGH


class AuditReport(BaseModel):
    invoice_id: str
    run_number: int
    trigger: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    invoice: InvoiceFields
    source_language: str | None = None
    translation_confidence: float | None = None
    translation_method: str | None = None
    validation_status: ValidationStatus
    recommendation: Recommendation
    recommendation_reasons: list[str]
    missing_fields: list[str]
    validation_issues: list[ValidationIssue]
    discrepancies: list[Discrepancy]
    discrepancy_summary: dict[str, int]
    rai_flags: list[RaiFlag]
    data_validation_note: str | None = None
    business_validation_note: str | None = None
    summary: str = ""
    summary_source: str = "template"  # llm | template
