"""Deterministic, label-driven parser for invoice header fields, totals and line items.

Labels for every language live in configs/field_labels.yaml, so the parser itself is
language-agnostic. It works on raw text (any language) and on table cells extracted from
PDFs and Word files; for scans without tables it falls back to row patterns.

The parser never invents values: anything it cannot read stays None and is reported as a
missing field by the Invoice Data Validation Agent.
"""

import re
from decimal import Decimal
from typing import Any

from invoice_auditor.domain.models import InvoiceFields, LineItem
from invoice_auditor.extraction.normalizers import parse_amount, parse_date

_NOT_LETTER = r"(?![^\W\d_])"
_SEGMENT_SPLIT = re.compile(r"\s{3,}|\t|\s\|\s")
_AMOUNT_TOKEN = re.compile(r"\(?-?[€$£₹]?\s?\d[\d.,'\u00a0\u202f ]*\d\)?|\d")
_PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-/_.]*[A-Za-z0-9]")
_ISO_CURRENCY = re.compile(r"\b(USD|EUR|GBP|INR|CHF|SEK)\b")
_ROW = re.compile(
    r"^(?P<code>[A-Z]{2,6}-?\d{2,8}[A-Z0-9-]*)\s+(?P<desc>.+?)\s+"
    r"(?P<qty>\d[\d.,]*)\s+(?P<price>\d[\d.,]*)\s+(?P<total>\d[\d.,]*)\s*$"
)
_HEADER_ORDER = ["invoice_number", "po_number", "invoice_date", "due_date", "currency", "vendor_name"]
_COLUMN_ORDER = ["item_code", "quantity", "unit_price", "line_total", "description"]


def _label_regex(labels: list[str]) -> re.Pattern[str]:
    alternation = "|".join(sorted(labels, key=len, reverse=True))
    return re.compile(
        rf"^\s*(?:{alternation}){_NOT_LETTER}\.?\s*(?:\((?P<paren>[^)]*)\))?\s*[:#]?\s*(?P<value>.*?)\s*$",
        re.IGNORECASE,
    )


def _last_amount(value: str, lang: str | None) -> Decimal | None:
    cleaned = _PERCENT.sub(" ", value)
    tokens = _AMOUNT_TOKEN.findall(cleaned)
    return parse_amount(tokens[-1], lang) if tokens else None


def _identifier(value: str) -> str | None:
    match = _IDENTIFIER.search(value or "")
    return match.group(0).upper() if match else None


class FieldParser:
    def __init__(self, labels_cfg: dict[str, Any]) -> None:
        self.header = {f: _label_regex(v) for f, v in labels_cfg["header"].items()}
        self.totals = {f: _label_regex(v) for f, v in labels_cfg["totals"].items()}
        self.extras = {f: _label_regex(v) for f, v in labels_cfg.get("extras", {}).items()}
        self.columns = {
            f: [re.compile(rf"^(?:{label})\.?$", re.IGNORECASE) for label in sorted(v, key=len, reverse=True)]
            for f, v in labels_cfg["line_item_columns"].items()
        }
        self.symbols: dict[str, str] = labels_cfg.get("currency_symbols", {})

    # ------------------------------------------------------------------ public
    def parse(self, text: str, tables: list[list[list[str]]] | None = None, lang: str | None = None) -> InvoiceFields:
        fields = InvoiceFields()
        lines = [line.strip().strip("|").strip() for line in (text or "").splitlines()]
        lines = [line for line in lines if line]

        for index, line in enumerate(lines):
            for segment in _SEGMENT_SPLIT.split(line):
                self._parse_segment(segment.strip(), fields, lang, next_line=self._next(lines, index))

        if not fields.currency:
            fields.currency = self._detect_currency(text)
        fields.line_items = self._line_items_from_tables(tables or [], lang) or self._line_items_from_text(lines, lang)
        return fields

    def merge_missing(self, primary: InvoiceFields, secondary: InvoiceFields) -> InvoiceFields:
        """Fill fields the primary parse missed (e.g. from the English translation)."""
        merged = primary.model_copy(deep=True)
        for name in InvoiceFields.model_fields:
            if name in ("line_items", "extras"):
                continue
            if getattr(merged, name) is None and getattr(secondary, name) is not None:
                setattr(merged, name, getattr(secondary, name))
        if not merged.line_items and secondary.line_items:
            merged.line_items = secondary.line_items
        for key, value in secondary.extras.items():
            merged.extras.setdefault(key, value)
        return merged

    # ----------------------------------------------------------------- helpers
    @staticmethod
    def _next(lines: list[str], index: int) -> str | None:
        return lines[index + 1] if index + 1 < len(lines) else None

    def _parse_segment(self, segment: str, fields: InvoiceFields, lang: str | None, next_line: str | None) -> None:
        if not segment:
            return
        for name, pattern in self.extras.items():
            if match := pattern.match(segment):
                if match.group("value"):
                    fields.extras.setdefault(name, match.group("value").strip())
                return
        for name in ("subtotal", "tax", "total"):
            pattern = self.totals.get(name)
            if pattern and (match := pattern.match(segment)):
                self._apply_total(name, match, segment, fields, lang)
                return
        for name in _HEADER_ORDER:
            pattern = self.header.get(name)
            if pattern and (match := pattern.match(segment)):
                value = match.group("value").strip() or (next_line or "").strip()
                self._apply_header(name, value, fields, lang)
                return

    def _apply_total(self, name: str, match: re.Match, segment: str, fields: InvoiceFields, lang: str | None) -> None:
        amount = _last_amount(match.group("value"), lang)
        if amount is None:
            return
        if name == "subtotal" and fields.subtotal_amount is None:
            fields.subtotal_amount = amount
        elif name == "tax" and fields.tax_amount is None:
            fields.tax_amount = amount
            if rate := _PERCENT.search(segment):
                fields.tax_rate = parse_amount(rate.group(1), lang)
        elif name == "total":
            fields.total_amount = amount  # the last "total" line on an invoice is the grand total

    def _apply_header(self, name: str, value: str, fields: InvoiceFields, lang: str | None) -> None:
        if getattr(fields, name) is not None or not value:
            return
        if name in ("invoice_number", "po_number"):
            setattr(fields, name, _identifier(value))
        elif name in ("invoice_date", "due_date"):
            setattr(fields, name, parse_date(value, lang))
        elif name == "currency":
            code = re.search(r"[A-Za-z]{3}", value)
            fields.currency = code.group(0).upper() if code else self._detect_currency(value)
        elif name == "vendor_name":
            fields.vendor_name = value.strip(" :")

    def _detect_currency(self, text: str) -> str | None:
        if match := _ISO_CURRENCY.search(text or ""):
            return match.group(1)
        counts = {code: (text or "").count(symbol) for symbol, code in self.symbols.items()}
        best = max(counts, key=counts.get, default=None)
        return best if best and counts[best] else None

    def _map_columns(self, header_row: list[str]) -> dict[str, int]:
        mapping: dict[str, int] = {}
        for index, cell in enumerate(header_row):
            label = re.sub(r"\s+", " ", (cell or "").strip())
            for field in _COLUMN_ORDER:
                if field not in mapping and any(p.match(label) for p in self.columns.get(field, [])):
                    mapping[field] = index
                    break
        return mapping

    def _line_items_from_tables(self, tables: list[list[list[str]]], lang: str | None) -> list[LineItem]:
        best: list[LineItem] = []
        for table in tables:
            for header_index, row in enumerate(table[:3]):
                mapping = self._map_columns(row)
                if len(mapping) >= 3 and ("quantity" in mapping or "line_total" in mapping):
                    items = self._rows_to_items(table[header_index + 1:], mapping, lang)
                    if len(items) > len(best):
                        best = items
                    break
        return best

    def _rows_to_items(self, rows: list[list[str]], mapping: dict[str, int], lang: str | None) -> list[LineItem]:
        items: list[LineItem] = []

        def cell(row: list[str], field: str) -> str | None:
            idx = mapping.get(field)
            return row[idx].strip() if idx is not None and idx < len(row) and row[idx] else None

        for row in rows:
            first = " ".join(c for c in row if c).strip()
            if not first or any(p.match(first) for p in self.totals.values()):
                continue
            code, desc = cell(row, "item_code"), cell(row, "description")
            qty, total = parse_amount(cell(row, "quantity"), lang), parse_amount(cell(row, "line_total"), lang)
            if not (code or desc) or (qty is None and total is None):
                continue
            items.append(LineItem(
                line_number=len(items) + 1,
                item_code=code.upper() if code else None,
                description=desc,
                description_original=desc,
                quantity=qty,
                unit_price=parse_amount(cell(row, "unit_price"), lang),
                line_total=total,
            ))
        return items

    def _line_items_from_text(self, lines: list[str], lang: str | None) -> list[LineItem]:
        items: list[LineItem] = []
        for line in lines:
            cleaned = re.sub(r"\s*\|\s*", "  ", line).strip()
            if match := _ROW.match(cleaned):
                desc = match.group("desc").strip()
                items.append(LineItem(
                    line_number=len(items) + 1,
                    item_code=match.group("code").upper(),
                    description=desc,
                    description_original=desc,
                    quantity=parse_amount(match.group("qty"), lang),
                    unit_price=parse_amount(match.group("price"), lang),
                    line_total=parse_amount(match.group("total"), lang),
                ))
        return items
