"""Visual language of the dashboard.

Palette: deep harbour blue for structure; green, amber and red are reserved for outcomes
and always paired with a text label (never colour alone). One bold element: the audit
stamp, shared with the HTML report."""

import html
from decimal import Decimal
from typing import Any

import streamlit as st

INK = "#1b2733"
HARBOUR = "#1f4e79"
MUTED = "#5b6b7a"
OUTCOME_COLOURS = {"approve": "#1e7f4f", "review": "#a96400", "reject": "#b3261e"}

_CSS = f"""
@import url('https://fonts.googleapis.com/css2?family=Public+Sans:wght@400;600;800&display=swap');
html, body, [data-testid="stAppViewContainer"], [data-testid="stSidebar"], button, input, textarea {{
  font-family: 'Public Sans', 'Segoe UI', system-ui, sans-serif;
}}
[data-testid="stAppViewContainer"] {{ font-variant-numeric: tabular-nums; }}
h1, h2, h3 {{ color: {INK}; letter-spacing: -0.01em; }}
.headline {{ font-size: 2.6rem; font-weight: 800; line-height: 1.1; color: {INK}; margin: 0.2rem 0 0.4rem; }}
.headline-sub {{ color: {MUTED}; font-size: 1.05rem; margin-bottom: 1.4rem; max-width: 70ch; }}
.stamp {{ display: inline-block; transform: rotate(-5deg); border: 3px double currentColor; padding: 6px 16px;
  font-weight: 800; font-size: 1.6rem; letter-spacing: .05em; text-transform: uppercase; margin-top: .6rem; }}
.stamp small {{ display: block; font-size: .72rem; font-weight: 600; letter-spacing: .01em; text-transform: none; }}
.outcome {{ font-weight: 700; }}
.reason {{ color: {MUTED}; margin: .15rem 0 0; }}
@media (prefers-reduced-motion: reduce) {{ .stamp {{ transform: none; }} }}
"""


def apply() -> None:
    st.html(f"<style>{_CSS}</style>")


def stamp(recommendation: str | None, caption: str) -> str:
    key = (recommendation or "review").lower()
    colour = OUTCOME_COLOURS.get(key, MUTED)
    return (f'<div class="stamp" style="color:{colour}" role="img" aria-label="Recommendation: {html.escape(key)}">'
            f'{html.escape(key)}<small>{html.escape(caption)}</small></div>')


def outcome_label(row: dict[str, Any]) -> str:
    status, final = row.get("processing_status"), row.get("final_decision")
    if final == "approve":
        return "Approved"
    if final == "reject":
        return "Rejected"
    return {"awaiting_review": "Needs decision", "processing": "Processing", "detected": "Processing",
            "failed": "Could not be read"}.get(status, status or "Unknown")


def money(value: Any, currency: str | None = None) -> str:
    if value is None or value == "":
        return "missing"
    try:
        amount = Decimal(str(value))
    except ArithmeticError:
        return str(value)
    return f"{amount:,.2f} {currency or ''}".strip()


def percent(value: Any) -> str:
    return "-" if value is None else f"{float(value):.0%}"


def language_name(code: str | None) -> str:
    return {"en": "English", "es": "Spanish", "de": "German", "fr": "French", "it": "Italian"}.get(code or "", code or "-")
