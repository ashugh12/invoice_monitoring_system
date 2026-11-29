"""OCR for scanned invoices (PNG/JPEG/TIFF) with Tesseract and multilingual language packs."""

from pathlib import Path

import pytesseract
from PIL import Image, ImageOps

from invoice_auditor.domain.models import ExtractionResult

_MIN_WIDTH = 1600  # upscale small scans; Tesseract is most accurate around 300 dpi


def _prepare(image: Image.Image) -> Image.Image:
    image = ImageOps.exif_transpose(image).convert("L")
    if image.width < _MIN_WIDTH:
        ratio = _MIN_WIDTH / image.width
        image = image.resize((int(image.width * ratio), int(image.height * ratio)), Image.LANCZOS)
    return ImageOps.autocontrast(image)


def ocr_image(image: Image.Image, *, languages: str) -> str:
    # psm 6: assume a uniform block of text, which keeps table rows on one line.
    return pytesseract.image_to_string(_prepare(image), lang=languages, config="--oem 1 --psm 6")


def extract_image(path: Path, *, ocr_languages: str) -> ExtractionResult:
    with Image.open(path) as img:
        frames = getattr(img, "n_frames", 1)
        texts = []
        for index in range(frames):
            img.seek(index)
            texts.append(ocr_image(img.copy(), languages=ocr_languages))
    return ExtractionResult(raw_text="\n".join(texts).strip(), method="tesseract", page_count=frames)
