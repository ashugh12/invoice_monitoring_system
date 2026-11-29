"""Landing page: the invoices waiting for a human decision, oldest first."""

import streamlit as st

from dashboard import db, theme
from dashboard.pages_registry import PAGES
from dashboard.views.common import database_error, open_invoice


def render() -> None:
    try:
        queue = db.review_queue()
        counts = db.status_counts()
    except Exception as exc:
        database_error(exc)
        return

    waiting = len(queue)
    if waiting:
        headline = f"{waiting} invoice{'s' if waiting != 1 else ''} need{'s' if waiting == 1 else ''} your decision"
    else:
        headline = "Nothing is waiting for you"
    done = counts.get("completed", 0)
    working = counts.get("processing", 0) + counts.get("detected", 0)
    failed = counts.get("failed", 0)
    detail = f"{done} audited and closed, {working} being processed now"
    if failed:
        detail += f", {failed} could not be read"
    st.html(f'<p class="headline">{headline}</p><p class="headline-sub">{detail}. Invoices that match their '
            f"purchase order are approved automatically; you only see the ones that need judgement.</p>")

    if not waiting:
        if st.button("Browse all invoices"):
            st.switch_page(PAGES["invoices"])
        return

    for item in queue:
        with st.container(border=True):
            left, right = st.columns([5, 1], vertical_alignment="center")
            with left:
                st.markdown(f"**{item['invoice_number'] or 'Invoice without a number'}** from "
                            f"{item['vendor_name'] or 'an unknown vendor'}, "
                            f"{theme.money(item['total_amount'], item['currency'])}")
                reasons = (item["recommendation_reason"] or "").split("; ")
                st.html("".join(f'<p class="reason">{r}</p>' for r in reasons[:3] if r))
            with right:
                if st.button("Open", key=f"open-{item['invoice_id']}", width="stretch"):
                    open_invoice(item["invoice_id"])
