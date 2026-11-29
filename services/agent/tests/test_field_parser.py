from decimal import Decimal

import pytest

from invoice_auditor.extraction.field_parser import FieldParser
from tests.conftest import SAMPLES_DIR

GERMAN_OCR_TEXT = """RECHNUNG
Spedition Müller GmbH
USt-IdNr.: DE123456789
Rechnungsnummer: RE-2026-7781
Rechnungsdatum: 12.10.2026
Lieferant: Spedition Müller GmbH
Bestellnummer: PO-1003
Währung: EUR
Artikelnr. Beschreibung Menge Einzelpreis Gesamt
FRT-2001 Luftfracht pro kg 650 4,80 3.120,00
CUS-1001 Zollabfertigungsgebühr 1 175,00 175,00
Zwischensumme: 3.295,00
MwSt. 19%: 626,05
Gesamtbetrag: 3.921,05 EUR
"""


@pytest.fixture
def parser(config):
    return FieldParser(config.field_labels)


def test_parses_german_scan_text_without_tables(parser):
    fields = parser.parse(GERMAN_OCR_TEXT, [], "de")
    assert fields.invoice_number == "RE-2026-7781"
    assert fields.po_number == "PO-1003"
    assert fields.currency == "EUR"
    assert str(fields.invoice_date) == "2026-10-12"
    assert fields.tax_rate == Decimal("19")
    assert fields.total_amount == Decimal("3921.05")
    assert fields.extras["vendor_tax_id"] == "DE123456789"  # "USt-IdNr." is not mistaken for a tax amount
    assert [(i.item_code, i.quantity, i.line_total) for i in fields.line_items] == [
        ("FRT-2001", Decimal("650"), Decimal("3120.00")), ("CUS-1001", Decimal("1"), Decimal("175.00"))]


def test_parses_spanish_table(parser):
    tables = [[["Código", "Descripción", "Cantidad", "Precio unitario", "Importe"],
               ["FRT-3001", "Transporte por carretera por palé", "40", "93,50", "3.740,00"],
               ["", "", "", "", ""]]]
    text = "Número de factura: FAC-2026-0457\nIVA (21%): 1.109,85\nTotal a pagar: 6.394,85 €"
    fields = parser.parse(text, tables, "es")
    assert fields.invoice_number == "FAC-2026-0457"
    assert fields.currency == "EUR"  # from the € symbol
    assert fields.tax_amount == Decimal("1109.85")
    assert len(fields.line_items) == 1 and fields.line_items[0].unit_price == Decimal("93.50")


def test_merge_missing_only_fills_gaps(parser):
    primary = parser.parse("Invoice Number: A-100", [], "en")
    secondary = parser.parse("Invoice Number: B-200\nPO Number: PO-9", [], "en")
    merged = parser.merge_missing(primary, secondary)
    assert merged.invoice_number == "A-100" and merged.po_number == "PO-9"


@pytest.mark.skipif(not SAMPLES_DIR.exists(), reason="sample invoices not generated")
def test_sample_pdf_end_to_end(parser):
    from invoice_auditor.extraction.pdf_extractor import extract_pdf

    extraction = extract_pdf(SAMPLES_DIR / "INV-2026-1001_global-freight_en.pdf", ocr_languages="eng")
    fields = parser.parse(extraction.raw_text, extraction.tables, "en")
    assert fields.total_amount == Decimal("5295.00")
    assert [i.item_code for i in fields.line_items] == ["FRT-1001", "CUS-1001", "DOC-1001"]
