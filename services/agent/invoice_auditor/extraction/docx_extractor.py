"""Word (.docx) extraction preserving the order of paragraphs and tables."""

from pathlib import Path

import docx
from docx.table import Table
from docx.text.paragraph import Paragraph

from invoice_auditor.domain.models import ExtractionResult


def extract_docx(path: Path) -> ExtractionResult:
    document = docx.Document(str(path))
    lines: list[str] = []
    tables: list[list[list[str]]] = []
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = Paragraph(child, document).text.strip()
            if text:
                lines.append(text)
        elif tag == "tbl":
            rows = [[cell.text.strip() for cell in row.cells] for row in Table(child, document).rows]
            tables.append(rows)
            lines.extend("  ".join(cell for cell in row if cell) for row in rows)
    return ExtractionResult(raw_text="\n".join(lines), method="docx", page_count=1, tables=tables)
