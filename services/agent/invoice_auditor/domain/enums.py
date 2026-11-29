"""Closed vocabularies shared by agents, storage and the API."""

from enum import StrEnum


class FileType(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    IMAGE = "image"
    UNSUPPORTED = "unsupported"


class ProcessingStatus(StrEnum):
    DETECTED = "detected"
    PROCESSING = "processing"
    AWAITING_REVIEW = "awaiting_review"
    COMPLETED = "completed"
    FAILED = "failed"


class Severity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return ["info", "low", "medium", "high", "critical"].index(self.value)


class ValidationStatus(StrEnum):
    PASSED = "passed"
    PARTIAL = "partial"
    FAILED = "failed"


class Recommendation(StrEnum):
    APPROVE = "approve"
    REVIEW = "review"
    REJECT = "reject"


class TranslationMethod(StrEnum):
    LLM = "llm"
    GLOSSARY_FALLBACK = "glossary_fallback"
    NOT_REQUIRED = "not_required"


class RunTrigger(StrEnum):
    INITIAL = "initial"
    HUMAN_CORRECTION = "human_correction"
