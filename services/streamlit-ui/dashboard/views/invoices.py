"""All invoices, with the full audit record and the human-in-the-loop actions."""

import csv
import io
import json
from typing import Any

import pandas as pd
import streamlit as st

from dashboard import agent_client, db, theme
from dashboard.views.common import auditor_name, database_error, refresh, require_auditor

OUTCOMES = ["All", "Needs decision", "Approved", "Rejected", "Processing", "Could not be read"]
HEADER_FIELDS = {
    "invoice_number": "Invoice number", "vendor_name": "Vendor", "po_number": "Purchase order",
    "invoice_date": "Invoice date", "due_date": "Due date", "currency": "Currency",
    "subtotal_amount": "Subtotal", "tax_rate": "Tax rate (%)", "tax_amount": "Tax", "total_amount": "Total",
}
LINE_FIELDS = {"item_code": "item code", "description": "description", "quantity": "quantity",
               "unit_price": "unit price", "line_total": "line total"}


def render() -> None:
    st.title("Invoices")
    try:
        frame = db.invoices()
    except Exception as exc:
        database_error(exc)
        return
    if frame.empty:
        st.info("No invoices yet. Add files on the Add invoices page or drop them into the incoming folder.")
        return

    frame["outcome"] = [theme.outcome_label(r) for r in frame.to_dict("records")]
    left, right = st.columns([1, 2])
    outcome = left.selectbox("Outcome", OUTCOMES)
    vendor = right.text_input("Vendor contains", placeholder="Type part of a vendor name")
    view = frame
    if outcome != "All":
        view = view[view["outcome"] == outcome]
    if vendor:
        view = view[view["vendor_name"].fillna("").str.contains(vendor, case=False)]

    selection = st.dataframe(
        view[["invoice_number", "vendor_name", "invoice_date", "total_amount", "currency", "outcome",
              "source_language", "file_name"]],
        hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
        column_config={
            "invoice_number": "Invoice", "vendor_name": "Vendor", "invoice_date": "Date",
            "total_amount": st.column_config.NumberColumn("Total", format="%.2f"), "currency": "Cur.",
            "outcome": "Outcome", "source_language": "Language", "file_name": "File",
        },
    )
    rows = selection.selection.rows if selection and selection.selection else []
    if rows:
        st.session_state["selected_invoice"] = view.iloc[rows[0]]["invoice_id"]
    selected = st.session_state.get("selected_invoice")
    if selected:
        st.divider()
        render_detail(selected)
    else:
        st.caption("Select a row to see its audit record.")


def render_detail(invoice_id: str) -> None:
    row = db.invoice(invoice_id)
    if row is None:
        st.warning("That invoice no longer exists.")
        return
    runs = db.runs(invoice_id)
    latest = runs[0] if runs else None
    corrected = db.latest_corrections(invoice_id)
    po_number = corrected.get("po_number") or row["po_number"]
    report: dict[str, Any] = (latest or {}).get("report_json") or {}

    head, mark = st.columns([4, 1])
    with head:
        st.header(row["invoice_number"] or "Invoice without a number")
        st.write(f"{row['vendor_name'] or 'Unknown vendor'}, {theme.money(row['total_amount'], row['currency'])}, "
                 f"PO {po_number or 'not stated'}{' (corrected)' if 'po_number' in corrected else ''}")
        st.caption(f"File {row['file_name']}, read with {row['extraction_method'] or '-'}; "
                   f"status: {theme.outcome_label(row).lower()}")
    with mark:
        if row["recommendation"]:
            caption = f"decided by {row['decided_by']}" if row["final_decision"] else "awaiting your decision"
            st.html(theme.stamp(row["final_decision"] or row["recommendation"], caption))

    if row["processing_status"] == "awaiting_review":
        _decision_panel(row, report)
    if row["processing_status"] == "failed":
        st.error(f"This file could not be audited: {row['error_message']}")
        if row["file_type"] != "unsupported" and st.button("Try again"):
            _run_action(lambda: agent_client.retry(invoice_id), "Audit restarted.")

    tabs = st.tabs(["Summary", "Line items", "Differences", "Original text", "History", "Report"])
    with tabs[0]:
        _summary_tab(row, latest, report)
    with tabs[1]:
        items = db.line_items(invoice_id)
        if items:
            st.dataframe(pd.DataFrame(items), hide_index=True, width="stretch", column_config={
                "line_number": "#", "item_code": "Item", "description": "Description (English)",
                "description_original": "As written", "quantity": "Qty", "unit_price": "Unit price",
                "line_total": "Line total"})
        else:
            st.info("No line items could be read from this invoice.")
    with tabs[2]:
        _differences_tab(latest, report)
    with tabs[3]:
        _text_tab(row)
    with tabs[4]:
        _history_tab(invoice_id, runs)
    with tabs[5]:
        _report_tab(row, latest, report)


def _run_action(action, success: str) -> None:
    try:
        with st.spinner("Working..."):
            result = action()
    except agent_client.AgentError as exc:
        st.error(f"That did not go through: {exc}")
        return
    if isinstance(result, dict) and result.get("recommendation"):
        success += f" Now recommended: {result['recommendation']}."
    st.toast(success)
    refresh()


def _decision_panel(row: dict[str, Any], report: dict[str, Any]) -> None:
    with st.container(border=True):
        st.subheader("Your decision")
        for reason in report.get("recommendation_reasons", [])[:4]:
            st.write(f"- {reason}")
        if not require_auditor():
            return
        with st.form(f"decide-{row['invoice_id']}"):
            choice = st.radio("Decision", ["Approve", "Reject"], horizontal=True, index=None)
            comment = st.text_area("Why (kept in the audit trail)", max_chars=2000)
            if st.form_submit_button("Record decision", type="primary"):
                if choice is None:
                    st.warning("Choose approve or reject first.")
                else:
                    _run_action(lambda: agent_client.decide(row["invoice_id"], choice.lower(), auditor_name(), comment),
                                f"Decision recorded: {choice.lower()}.")


def _summary_tab(row: dict[str, Any], latest: dict[str, Any] | None, report: dict[str, Any]) -> None:
    if latest:
        st.write(latest["summary"] or "")
        st.caption(f"Run {latest['run_number']} ({latest['trigger'].replace('_', ' ')}); summary written by "
                   f"{'the reporting agent' if report.get('summary_source') == 'llm' else 'a fixed template'}.")
    corrections = db.latest_corrections(row["invoice_id"])
    facts = []
    for field, label in HEADER_FIELDS.items():
        corrected = field in corrections
        value = corrections[field] if corrected else row[field]
        facts.append({"Field": label, "Value": "" if value is None else str(value),
                      "Source": "corrected by a person" if corrected else "read from the document"})
    st.dataframe(pd.DataFrame(facts), hide_index=True, width="stretch")
    if row["source_language"] and row["source_language"] != "en":
        st.caption(f"Translated from {theme.language_name(row['source_language'])} with "
                   f"{theme.percent(row['translation_confidence'])} confidence "
                   f"({(row['translation_method'] or '').replace('_', ' ')}).")
    for flag in row.get("rai_flags") or []:
        st.warning(f"Responsible-AI flag ({flag['code'].replace('_', ' ')}): {flag['detail']}")
    if row["processing_status"] not in ("processing", "detected") and row["raw_extracted_text"]:
        _correction_form(row)


def _correction_form(row: dict[str, Any]) -> None:
    with st.expander("Correct a value and re-check"):
        st.caption("The original reading is kept; your correction is stored alongside it and the invoice is "
                   "validated again with the corrected value.")
        if not require_auditor():
            return
        options = dict(HEADER_FIELDS)
        for item in db.line_items(row["invoice_id"]):
            for attribute, label in LINE_FIELDS.items():
                options[f"line_items[{item['line_number']}].{attribute}"] = f"Line {item['line_number']} {label}"
        with st.form(f"correct-{row['invoice_id']}"):
            field = st.selectbox("Field", list(options), format_func=options.get)
            value = st.text_input("Correct value", help="Dates as YYYY-MM-DD; amounts like 1234.56")
            comment = st.text_input("Reason")
            if st.form_submit_button("Save correction and re-check", type="primary"):
                _run_action(lambda: agent_client.correct(row["invoice_id"],
                                                         [{"field_name": field, "corrected_value": value}],
                                                         auditor_name(), comment),
                            "Correction saved and invoice re-checked.")


def _differences_tab(latest: dict[str, Any] | None, report: dict[str, Any]) -> None:
    if latest is None:
        st.info("This invoice has not been validated yet.")
        return
    found = db.discrepancies(latest["run_id"])
    if found:
        st.dataframe(pd.DataFrame(found), hide_index=True, width="stretch", column_config={
            "severity": "Severity", "discrepancy_type": "Type", "field_name": "Field",
            "invoice_value": "On invoice", "erp_value": "In ERP", "deviation_pct": "Deviation %",
            "message": "Detail"})
    else:
        st.success("The invoice matches its purchase order within tolerance.")
    issues = report.get("validation_issues", [])
    if issues:
        st.subheader("Data checks")
        st.dataframe(pd.DataFrame(issues)[["severity", "field", "message"]], hide_index=True,
                     width="stretch")


def _text_tab(row: dict[str, Any]) -> None:
    left, right = st.columns(2)
    left.markdown(f"**As read ({theme.language_name(row['source_language'])})**")
    left.code(row["raw_extracted_text"] or "(nothing extracted)", language=None, wrap_lines=True)
    right.markdown("**English**")
    right.code(row["translated_text"] or "(no translation)", language=None, wrap_lines=True)


def _history_tab(invoice_id: str, runs: list[dict[str, Any]]) -> None:
    st.markdown("**Validation runs**")
    st.dataframe(pd.DataFrame([{k: r[k] for k in ("run_number", "trigger", "recommendation", "validation_status",
                                                   "created_at")} for r in runs]), hide_index=True,
                 width="stretch")
    feedback = db.feedback(invoice_id)
    st.markdown("**Human decisions and corrections**")
    if feedback:
        st.dataframe(pd.DataFrame(feedback), hide_index=True, width="stretch")
    else:
        st.caption("None yet.")
    st.markdown("**File events**")
    st.dataframe(pd.DataFrame(db.file_events(invoice_id)), hide_index=True, width="stretch")


def _report_tab(row: dict[str, Any], latest: dict[str, Any] | None, report: dict[str, Any]) -> None:
    if latest is None:
        st.info("No report yet.")
        return
    name = row["invoice_number"] or row["invoice_id"]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=["severity", "discrepancy_type", "field_name", "invoice_value",
                                                "erp_value", "deviation_pct", "message"])
    writer.writeheader()
    writer.writerows(db.discrepancies(latest["run_id"]))
    a, b, c = st.columns(3)
    a.download_button("Download HTML report", latest["report_html"] or "", f"{name}-run{latest['run_number']}.html",
                      "text/html")
    b.download_button("Download JSON", json.dumps(report, indent=2, ensure_ascii=False),
                      f"{name}-run{latest['run_number']}.json", "application/json")
    c.download_button("Download discrepancies (CSV)", buffer.getvalue(), f"{name}-run{latest['run_number']}.csv",
                      "text/csv")
    st.caption("The HTML report opens in your browser after download. It is not embedded here because it contains "
               "model-written text, and embedded HTML would run with the dashboard's permissions.")
