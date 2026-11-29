from datetime import date
from decimal import Decimal

import pytest

from invoice_auditor.extraction.normalizers import parse_amount, parse_date


@pytest.mark.parametrize("text, lang, expected", [
    ("1,234.56", "en", "1234.56"),
    ("$5,295.00", "en", "5295.00"),
    ("1.234,56 €", "de", "1234.56"),
    ("3.120,00", "de", "3120.00"),
    ("2 560,00", "fr", "2560.00"),
    ("93,50", "es", "93.50"),
    ("4.80", "en", "4.80"),
    ("1.500", "de", "1500"),
    ("(12.50)", "en", "-12.50"),
    ("650", "de", "650"),
])
def test_parse_amount_respects_locale(text, lang, expected):
    assert parse_amount(text, lang) == Decimal(expected)


def test_parse_amount_rejects_non_numbers():
    assert parse_amount("n/a") is None
    assert parse_amount(None) is None


@pytest.mark.parametrize("text, expected", [
    ("2026-10-05", date(2026, 10, 5)),
    ("12.10.2026", date(2026, 10, 12)),
    ("15/10/2026", date(2026, 10, 15)),
    ("October 22, 2026", date(2026, 10, 22)),
    ("22. Oktober 2026", date(2026, 10, 22)),
    ("8 de octubre de 2026", date(2026, 10, 8)),
    ("08 octobre 2026", date(2026, 10, 8)),
    ("10/22/2026", date(2026, 10, 22)),  # US order recognised when the day cannot be a month
])
def test_parse_date_formats(text, expected):
    assert parse_date(text) == expected
