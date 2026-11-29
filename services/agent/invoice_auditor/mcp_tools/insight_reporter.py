"""Insight Reporter Tool: assembles the audit report and applies the recommendation policy.

The recommendation is deterministic (configs/rules.yaml). The narrative summary is written
afterwards by the Reporting Agent; template_summary() is its offline fallback."""

from collections import Counter
from typing import Any

from invoice_auditor.container import get_container
from invoice_auditor.domain.enums import Severity
from invoice_auditor.domain.models import (
    AuditReport,
    BusinessValidationResult,
    DataValidationResult,
    InvoiceFields,
    RaiFlag,
    TranslationResult,
)
from invoice_auditor.domain.recommendation import combined_status, decide


def build_report(*, invoice_id: str, run_number: int, trigger: str, fields: InvoiceFields,
                 translation: TranslationResult | None, data_validation: DataValidationResult,
                 business_validation: BusinessValidationResult, rai_flags: list[RaiFlag],
                 policy: dict[str, Any]) -> AuditReport:
    confidence = translation.confidence if translation else None
    # After a human correction the values were verified by a person, so machine-translation
    # confidence no longer gates the outcome (RAI flags still do).
    gating_confidence = None if trigger == "human_correction" else confidence
    recommendation, reasons = decide(
        policy=policy,
        missing_fields=data_validation.missing_fields,
        issues=data_validation.issues,
        discrepancies=business_validation.discrepancies,
        translation_confidence=gating_confidence,
        rai_flags=rai_flags,
    )
    counts = Counter(d.severity.value for d in business_validation.discrepancies)
    report = AuditReport(
        invoice_id=invoice_id,
        run_number=run_number,
        trigger=trigger,
        invoice=fields,
        source_language=translation.source_language if translation else None,
        translation_confidence=confidence,
        translation_method=translation.method.value if translation else None,
        validation_status=combined_status(data_validation.status, business_validation.status),
        recommendation=recommendation,
        recommendation_reasons=reasons,
        missing_fields=data_validation.missing_fields,
        validation_issues=data_validation.issues,
        discrepancies=business_validation.discrepancies,
        discrepancy_summary={s.value: counts.get(s.value, 0) for s in Severity},
        rai_flags=rai_flags,
        data_validation_note=data_validation.note,
        business_validation_note=business_validation.note,
    )
    report.summary = template_summary(report)
    return report


def template_summary(report: AuditReport) -> str:
    inv = report.invoice
    parts = [
        f"Invoice {inv.invoice_number or '(number missing)'} from {inv.vendor_name or 'an unknown vendor'} "
        f"for {inv.total_amount if inv.total_amount is not None else 'an unknown amount'} {inv.currency or ''}".strip()
        + f" is recommended for {report.recommendation.value.upper()}."
    ]
    material = [d for d in report.discrepancies if d.severity.rank >= Severity.MEDIUM.rank]
    if material:
        top = sorted(material, key=lambda d: d.severity.rank, reverse=True)[:2]
        parts.append(f"{len(material)} material difference(s) from the purchase order, e.g. "
                     + "; ".join(d.message for d in top) + ".")
    elif report.discrepancies:
        parts.append("Only minor differences from the purchase order were found.")
    else:
        parts.append("It matches the purchase order within tolerance.")
    if report.missing_fields:
        parts.append("Missing fields: " + ", ".join(report.missing_fields) + ".")
    arithmetic = [i for i in report.validation_issues if i.code.endswith("_mismatch")]
    if arithmetic:
        parts.append("Arithmetic check: " + arithmetic[0].message + ".")
    if report.source_language and report.source_language != "en" and report.translation_confidence is not None:
        parts.append(f"Translated from {report.source_language} with {report.translation_confidence:.0%} confidence "
                     f"({report.translation_method.replace('_', ' ') if report.translation_method else 'unknown'}).")
    if report.rai_flags:
        parts.append("The document contains text addressed to the AI system; it was ignored and flagged.")
    return " ".join(parts)


def create_report(invoice_id: str, run_number: int, trigger: str, fields: dict[str, Any],
                  data_validation: dict[str, Any], business_validation: dict[str, Any],
                  translation: dict[str, Any] | None = None, rai_flags: list[dict[str, Any]] | None = None
                  ) -> dict[str, Any]:
    report = build_report(
        invoice_id=invoice_id, run_number=run_number, trigger=trigger,
        fields=InvoiceFields.model_validate(fields),
        translation=TranslationResult.model_validate(translation) if translation else None,
        data_validation=DataValidationResult.model_validate(data_validation),
        business_validation=BusinessValidationResult.model_validate(business_validation),
        rai_flags=[RaiFlag.model_validate(f) for f in rai_flags or []],
        policy=get_container().config.rules.get("recommendation", {}),
    )
    return report.model_dump(mode="json")
