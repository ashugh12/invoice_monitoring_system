"""Entry point: streamlit run dashboard/app.py"""

import streamlit as st

from dashboard import theme
from dashboard.pages_registry import PAGES
from dashboard.views import ask, invoices, review_queue, system, upload

st.set_page_config(page_title="Invoice Auditor", page_icon="🧾", layout="wide")
theme.apply()

with st.sidebar:
    st.text_input("Your name", key="auditor", placeholder="e.g. Maria Lopez",
                  help="Recorded with every decision and correction you make.")

PAGES.update({
    "queue": st.Page(review_queue.render, title="Needs decision", url_path="queue", default=True),
    "invoices": st.Page(invoices.render, title="Invoices", url_path="invoices"),
    "ask": st.Page(ask.render, title="Ask about invoices", url_path="ask"),
    "upload": st.Page(upload.render, title="Add invoices", url_path="upload"),
    "system": st.Page(system.render, title="System status", url_path="system"),
})
st.navigation({
    "Audit": [PAGES["queue"], PAGES["invoices"]],
    "Tools": [PAGES["ask"], PAGES["upload"], PAGES["system"]],
}).run()
