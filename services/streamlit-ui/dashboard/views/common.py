"""Helpers shared by pages."""

import streamlit as st

from dashboard import db
from dashboard.pages_registry import PAGES


def auditor_name() -> str:
    return (st.session_state.get("auditor") or "").strip()


def require_auditor() -> bool:
    if auditor_name():
        return True
    st.info("Add your name in the sidebar to record decisions and corrections.")
    return False


def open_invoice(invoice_id: str) -> None:
    st.session_state["selected_invoice"] = invoice_id
    st.switch_page(PAGES["invoices"])


def database_error(exc: Exception) -> None:
    st.error("The audit database could not be reached, so nothing can be shown right now. "
             f"Check that the postgres service is healthy. Details: {exc}")


def refresh() -> None:
    db.clear_cache()
    st.rerun()
