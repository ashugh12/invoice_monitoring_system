"""Locale-aware parsing of amounts and dates found in invoices."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

# Languages that write 1.234,56 (decimal comma).
DECIMAL_COMMA_LANGS = {"de", "es", "fr", "it", "pt", "nl", "sv", "da", "pl", "fi", "no", "cs"}

_CURRENCY_NOISE = re.compile(r"(?i)\b(?:usd|eur|gbp|inr|chf|sek)\b|[€$£₹]")
_SPACES = re.compile(r"[\u00a0\u202f\u2009]")

MONTHS = {
    # en
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
    "oct": 10, "nov": 11, "dec": 12,
    # es
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
    "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
    # de
    "januar": 1, "jänner": 1, "februar": 2, "märz": 3, "maerz": 3, "mai": 5, "juni": 6, "juli": 7,
    "oktober": 10, "dezember": 12,
    # fr
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "juin": 6, "juillet": 7,
    "août": 8, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12,
}
_MONTH_ALT = "|".join(sorted(MONTHS, key=len, reverse=True))
_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_NUMERIC = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b")
_DAY_MONTH_NAME = re.compile(rf"\b(\d{{1,2}})\.?\s+(?:de\s+)?({_MONTH_ALT})\.?,?\s+(?:de\s+)?(\d{{4}})\b", re.IGNORECASE)
_MONTH_NAME_DAY = re.compile(rf"\b({_MONTH_ALT})\.?\s+(\d{{1,2}}),?\s+(\d{{4}})\b", re.IGNORECASE)


def parse_amount(text: str | None, lang: str | None = None) -> Decimal | None:
    """Parse '1.234,56 €', '$1,234.56', '1 234,56', '(12.50)' into a Decimal."""
    if text is None:
        return None
    s = _SPACES.sub(" ", str(text))
    s = _CURRENCY_NOISE.sub("", s).strip()
    negative = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = re.sub(r"[^\d.,' ]", "", s).strip().replace("'", "")
    s = re.sub(r"(?<=\d) (?=\d{3}(?:\D|$))", "", s).replace(" ", "")
    if not re.search(r"\d", s):
        return None

    decimal_comma = (lang or "").lower()[:2] in DECIMAL_COMMA_LANGS
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
    elif "," in s:
        parts = s.split(",")
        dec = "," if len(parts) == 2 and (len(parts[1]) != 3 or decimal_comma) else None
    elif "." in s:
        parts = s.split(".")
        thousands_only = len(parts) > 2 or (len(parts[1]) == 3 and decimal_comma)
        dec = None if thousands_only else "."
    else:
        dec = None

    if dec == ",":
        s = s.replace(".", "").replace(",", ".")
    elif dec == ".":
        s = s.replace(",", "")
    else:
        s = s.replace(",", "").replace(".", "")
    try:
        value = Decimal(s)
    except InvalidOperation:
        return None
    return -value if negative else value


def _safe_date(year: int, month: int, day: int) -> date | None:
    if year < 100:
        year += 2000
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_date(text: str | None, lang: str | None = None) -> date | None:
    """Parse ISO, day-first numeric, and month-name dates in EN/ES/DE/FR."""
    if not text:
        return None
    s = str(text).strip()
    if m := _ISO.search(s):
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if m := _DAY_MONTH_NAME.search(s):
        return _safe_date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)))
    if m := _MONTH_NAME_DAY.search(s):
        return _safe_date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))
    if m := _NUMERIC.search(s):
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        # Day-first everywhere unless the second number cannot be a month (US style).
        if b > 12 and a <= 12:
            return _safe_date(y, a, b)
        return _safe_date(y, b, a)
    return None


def money(value: Decimal | None) -> str:
    return "" if value is None else f"{value:,.2f}"
