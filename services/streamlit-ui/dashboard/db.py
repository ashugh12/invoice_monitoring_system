"""Read-only queries against the audit schema (role ui_ro has SELECT only)."""

from typing import Any

import pandas as pd
import streamlit as st
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from dashboard.settings import get_settings


@st.cache_resource(show_spinner=False)
def _pool() -> ConnectionPool:
    pool = ConnectionPool(get_settings().database_dsn, min_size=1, max_size=4, open=False, name="ui-pool",
                          kwargs={"row_factory": dict_row, "autocommit": True, "options": "-c search_path=audit"})
    pool.open(wait=True, timeout=15)
    return pool


def query(sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
    with _pool().connection() as conn:
        return conn.execute(sql, params).fetchall()


def clear_cache() -> None:
    st.cache_data.clear()


@st.cache_data(ttl=5, show_spinner=False)
def invoices() -> pd.DataFrame:
    rows = query("""
        SELECT invoice_id::text AS invoice_id, invoice_number, vendor_name, invoice_date, currency, total_amount,
               processing_status, recommendation, final_decision, decided_by, source_language,
               translation_confidence, file_name, detected_at
        FROM invoice_audit ORDER BY detected_at DESC""")
    return pd.DataFrame(rows)


@st.cache_data(ttl=5, show_spinner=False)
def review_queue() -> list[dict[str, Any]]:
    return query("""
        SELECT i.invoice_id::text AS invoice_id, i.invoice_number, i.vendor_name, i.total_amount, i.currency,
               i.recommendation_reason, i.detected_at,
               (SELECT count(*) FROM discrepancies d WHERE d.run_id =
                  (SELECT max(run_id) FROM validation_runs r WHERE r.invoice_id = i.invoice_id)) AS discrepancies
        FROM invoice_audit i WHERE i.processing_status = 'awaiting_review' ORDER BY i.detected_at""")


@st.cache_data(ttl=5, show_spinner=False)
def status_counts() -> dict[str, int]:
    rows = query("SELECT processing_status, count(*) AS n FROM invoice_audit GROUP BY 1")
    return {r["processing_status"]: int(r["n"]) for r in rows}


def invoice(invoice_id: str) -> dict[str, Any] | None:
    rows = query("SELECT * FROM invoice_audit WHERE invoice_id = %s", (invoice_id,))
    return rows[0] if rows else None


def line_items(invoice_id: str) -> list[dict[str, Any]]:
    return query("SELECT line_number, item_code, description, description_original, quantity, unit_price, line_total "
                 "FROM invoice_line_items WHERE invoice_id = %s ORDER BY line_number", (invoice_id,))


def runs(invoice_id: str) -> list[dict[str, Any]]:
    return query("SELECT run_id, run_number, trigger, validation_status, recommendation, recommendation_reason, "
                 "summary, report_json, report_html, created_at FROM validation_runs WHERE invoice_id = %s "
                 "ORDER BY run_number DESC", (invoice_id,))


def discrepancies(run_id: int) -> list[dict[str, Any]]:
    return query("SELECT severity, discrepancy_type, field_name, invoice_value, erp_value, deviation_pct, message "
                 "FROM discrepancies WHERE run_id = %s ORDER BY id", (run_id,))


def feedback(invoice_id: str) -> list[dict[str, Any]]:
    return query("SELECT corrected_at, corrected_by, feedback_type, field_name, original_value, corrected_value, "
                 "comment, revalidated FROM human_feedback WHERE invoice_id = %s ORDER BY corrected_at DESC",
                 (invoice_id,))


def latest_corrections(invoice_id: str) -> dict[str, str | None]:
    rows = query("SELECT field_name, corrected_value FROM v_latest_corrections WHERE invoice_id = %s", (invoice_id,))
    return {r["field_name"]: r["corrected_value"] for r in rows}


def file_events(invoice_id: str) -> list[dict[str, Any]]:
    return query("SELECT created_at, event_type, file_name, detail FROM file_events WHERE invoice_id = %s "
                 "ORDER BY created_at", (invoice_id,))
