from decimal import Decimal

import pytest

from invoice_auditor.domain.corrections import CorrectionError, apply_corrections, current_value
from invoice_auditor.domain.models import InvoiceFields, LineItem
from invoice_auditor.translation.glossary_translator import MAX_CONFIDENCE, GlossaryTranslator


def fields():
    return InvoiceFields(invoice_number="FA-1", vendor_name="Acme",
                         line_items=[LineItem(line_number=1, item_code="A-1", quantity=Decimal("2"))])


def test_corrections_overlay_without_mutating_original():
    original = fields()
    effective = apply_corrections(original, [
        {"field_name": "po_number", "corrected_value": "po-1004"},
        {"field_name": "line_items[1].quantity", "corrected_value": "3,5"},
        {"field_name": "vendor_name", "corrected_value": "Acme Logistics"},
    ])
    assert effective.po_number == "PO-1004" and effective.line_items[0].quantity == Decimal("3.5")
    assert effective.vendor_name == "Acme Logistics"
    assert original.po_number is None and original.line_items[0].quantity == Decimal("2")
    assert current_value(original, "line_items[1].quantity") == "2"


@pytest.mark.parametrize("name, value", [("line_items[7].quantity", "1"), ("raw_extracted_text", "x"),
                                         ("total_amount", "abc"), ("invoice_date", "soon")])
def test_invalid_corrections_are_rejected(name, value):
    with pytest.raises(CorrectionError):
        apply_corrections(fields(), [{"field_name": name, "corrected_value": value}])


def test_glossary_fallback_translates_labels_with_capped_confidence(config):
    translator = GlossaryTranslator(config.glossary)
    text, confidence = translator.translate("Número de pedido: PO-1002\nCantidad: 40", "es")
    assert "Po number: PO-1002" in text and "Quantity: 40" in text
    assert confidence <= MAX_CONFIDENCE


def test_language_detection_is_correct_under_concurrency():
    """Regression: langdetect's lazy global init raced when invoices were processed in parallel."""
    from concurrent.futures import ThreadPoolExecutor

    from invoice_auditor.translation.language_detection import detect_language

    texts = {
        "es": "Número de factura Proveedor Transportes Ibéricos Descripción Cantidad Precio unitario Importe "
              "Transporte por carretera por palé Almacenaje por palé y semana Gastos de documentación",
        "de": "Rechnungsnummer Lieferant Beschreibung Menge Einzelpreis Luftfracht pro kg Zahlungsbedingungen "
              "zahlbar innerhalb von dreißig Tagen",
        "fr": "Numéro de facture Fournisseur Désignation Quantité Prix unitaire Livraison du dernier kilomètre "
              "par colis Conditions de paiement",
    }
    jobs = [lang for lang in texts for _ in range(30)]
    with ThreadPoolExecutor(12) as pool:
        detected = list(pool.map(lambda lang: detect_language(texts[lang])[0], jobs))
    assert detected == jobs
