"""Recommendation policy: a deterministic, auditable mapping from findings to an outcome.

The LLM never decides the recommendation; it only explains it. This keeps the outcome
reproducible and defensible, and stops a document from talking its way to "approve".
"""

from typing import Any

from invoice_auditor.domain.enums import Recommendation, Severity, ValidationStatus
from invoice_auditor.domain.models import Discrepancy, RaiFlag, ValidationIssue


def severity_for_deviation(deviation_pct: float, bands: list[dict[str, Any]]) -> Severity:
    """Map an absolute deviation above tolerance (percent) to a severity band."""
    for band in bands:
        limit = band.get("max_pct")
        if limit is None or abs(deviation_pct) <= float(limit):
            return Severity(band["severity"])
    return Severity.CRITICAL


def combined_status(*statuses: ValidationStatus) -> ValidationStatus:
    if ValidationStatus.FAILED in statuses:
        return ValidationStatus.FAILED
    if ValidationStatus.PARTIAL in statuses:
        return ValidationStatus.PARTIAL
    return ValidationStatus.PASSED


def decide(
    *,
    policy: dict[str, Any],
    missing_fields: list[str],
    issues: list[ValidationIssue],
    discrepancies: list[Discrepancy],
    translation_confidence: float | None,
    rai_flags: list[RaiFlag],
) -> tuple[Recommendation, list[str]]:
    severities = [i.severity for i in issues] + [d.severity for d in discrepancies]
    reasons: list[str] = []

    reject_on = {Severity(s) for s in policy.get("reject_if_any_severity", ["critical"])}
    critical = [s for s in severities if s in reject_on]
    if critical:
        details = [d.message for d in discrepancies if d.severity in reject_on]
        details += [i.message for i in issues if i.severity in reject_on]
        reasons.append(f"{len(critical)} finding(s) at {'/'.join(sorted(s.value for s in reject_on))} severity")
        reasons.extend(details[:3])
        return Recommendation.REJECT, reasons

    review_on = {Severity(s) for s in policy.get("review_if_any_severity", ["high", "medium"])}
    flagged = [s for s in severities if s in review_on]
    if flagged:
        reasons.append(f"{len(flagged)} finding(s) need a human check")
        reasons.extend([d.message for d in discrepancies if d.severity in review_on][:3])
        reasons.extend([i.message for i in issues if i.severity in review_on][:2])
    if missing_fields and policy.get("review_if_missing_required_fields", True):
        reasons.append("missing required fields: " + ", ".join(missing_fields))
    threshold = policy.get("review_if_translation_confidence_below")
    if translation_confidence is not None and threshold is not None and translation_confidence < float(threshold):
        reasons.append(f"translation confidence {translation_confidence:.2f} is below {float(threshold):.2f}")
    if rai_flags and policy.get("review_if_rai_flags", True):
        reasons.append("responsible-AI flags: " + ", ".join(sorted({f.code for f in rai_flags})))

    if reasons:
        return Recommendation.REVIEW, reasons
    return Recommendation.APPROVE, ["all fields present, arithmetic consistent and invoice matches the purchase order"]
