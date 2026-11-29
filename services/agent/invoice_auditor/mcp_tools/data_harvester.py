"""Data Harvester Tool: extracts raw text, tables and key fields from PDF, DOCX and images."""

from pathlib import Path
from typing import Any

from invoice_auditor.container import get_container
from invoice_auditor.domain.enums import FileType
from invoice_auditor.extraction.docx_extractor import extract_docx
from invoice_auditor.extraction.image_extractor import extract_image
from invoice_auditor.extraction.pdf_extractor import extract_pdf
from invoice_auditor.translation.language_detection import detect_language


def harvest(file_path: str, file_type: str) -> dict[str, Any]:
    c = get_container()
    path = Path(file_path)
    kind = FileType(file_type)
    if kind is FileType.PDF:
        extraction = extract_pdf(path, ocr_languages=c.settings.ocr_languages, ocr_dpi=c.settings.ocr_dpi)
    elif kind is FileType.DOCX:
        extraction = extract_docx(path)
    elif kind is FileType.IMAGE:
        extraction = extract_image(path, ocr_languages=c.settings.ocr_languages)
    else:
        raise ValueError(f"unsupported file type: {file_type}")
    if not extraction.raw_text.strip():
        raise ValueError("no text could be extracted from the document")

    language, probability = detect_language(extraction.raw_text)
    fields = c.field_parser.parse(extraction.raw_text, extraction.tables, language)
    return {
        "extraction": extraction.model_dump(mode="json"),
        "language": language,
        "language_probability": round(probability, 3),
        "fields": fields.model_dump(mode="json"),
    }
