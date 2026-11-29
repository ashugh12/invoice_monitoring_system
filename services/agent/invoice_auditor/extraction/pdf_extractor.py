"""PDF extraction: embedded text layer first, OCR fallback for scanned PDFs."""

import logging
from pathlib import Path

import pdfplumber

from invoice_auditor.domain.models import ExtractionResult
from invoice_auditor.extraction.image_extractor import ocr_image

logger = logging.getLogger(__name__)

MIN_TEXT_CHARS_PER_PAGE = 25


def extract_pdf(path: Path, *, ocr_languages: str, ocr_dpi: int = 300) -> ExtractionResult:
    pages_text: list[str] = []
    tables: list[list[list[str]]] = []
    with pdfplumber.open(path) as pdf:
        page_count = len(pdf.pages)
        for page in pdf.pages:
            pages_text.append(page.extract_text(layout=False) or "")
            for table in page.extract_tables() or []:
                tables.append([[(cell or "").strip() for cell in row] for row in table])

    text = "\n".join(pages_text).strip()
    if len(text) >= MIN_TEXT_CHARS_PER_PAGE * max(page_count, 1) / 2:
        return ExtractionResult(raw_text=text, method="pdfplumber", page_count=page_count, tables=tables)

    # No usable text layer: render each page and OCR it.
    logger.info("pdf has no text layer, falling back to OCR", extra={"file": path.name})
    from pdf2image import convert_from_path

    images = convert_from_path(str(path), dpi=ocr_dpi)
    ocr_pages = [ocr_image(img, languages=ocr_languages) for img in images]
    return ExtractionResult(
        raw_text="\n".join(ocr_pages).strip(),
        method="pdf_ocr",
        page_count=page_count,
        warnings=["no embedded text layer; OCR used"],
    )
