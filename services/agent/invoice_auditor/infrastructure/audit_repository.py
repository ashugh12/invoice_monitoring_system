"""All SQL the agent executes against the audit schema.

The agent is the only service that writes application data. ERP data is never read here:
the agent role has no privileges on the erp schema (see db/init/05_grants.sql).
"""

from datetime import UTC, datetime
from typing import Any

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from invoice_auditor.domain.enums import ProcessingStatus
from invoice_auditor.domain.models import (
    AuditReport,
    ExtractionResult,
    InvoiceFields,
    LineItem,
    RaiFlag,
    TranslationResult,
)

_HEADER_COLUMNS = [
    "invoice_number", "vendor_name", "po_number", "invoice_date", "due_date", "currency",
    "subtotal_amount", "tax_rate", "tax_amount", "total_amount",
]


class AuditRepository:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def _one(self, sql: str, params: tuple | dict = ()) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            return conn.execute(sql, params).fetchone()

    def _all(self, sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
        with self._pool.connection() as conn:
            return conn.execute(sql, params).fetchall()

    def _exec(self, sql: str, params: tuple | dict = ()) -> None:
        with self._pool.connection() as conn:
            conn.execute(sql, params)

    # ------------------------------------------------------------------ monitor
    def find_by_checksum(self, checksum: str) -> dict[str, Any] | None:
        return self._one(
            "SELECT invoice_id, file_name, processing_status FROM invoice_audit WHERE file_checksum = %s",
            (checksum,),
        )

    def known_checksums(self, checksums: list[str]) -> set[str]:
        if not checksums:
            return set()
        rows = self._all("SELECT file_checksum FROM invoice_audit WHERE file_checksum = ANY(%s)", (checksums,))
        return {r["file_checksum"] for r in rows}

    def claim_file(self, *, invoice_id: str, file_name: str, file_path: str, checksum: str, file_type: str,
                   size: int, thread_id: str, status: ProcessingStatus, error: str | None = None) -> bool:
        """Atomically register a new file. Returns False if the checksum is already known,
        which makes concurrent monitors (or replicas) safe."""
        row = self._one(
            """
            INSERT INTO invoice_audit (invoice_id, file_name, file_path, file_checksum, file_type,
                                       file_size_bytes, processing_status, thread_id, error_message)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (file_checksum) DO NOTHING
            RETURNING invoice_id
            """,
            (invoice_id, file_name, file_path, checksum, file_type, size, status.value, thread_id, error),
        )
        return row is not None

    def record_file_event(self, *, file_name: str, file_path: str, event_type: str, checksum: str | None = None,
                          detail: str | None = None, invoice_id: str | None = None) -> None:
        self._exec(
            "INSERT INTO file_events (invoice_id, file_name, file_path, file_checksum, event_type, detail) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (invoice_id, file_name, file_path, checksum, event_type, detail),
        )

    def update_file_path(self, invoice_id: str, file_path: str) -> None:
        self._exec("UPDATE invoice_audit SET file_path = %s WHERE invoice_id = %s", (file_path, invoice_id))

    def set_status(self, invoice_id: str, status: ProcessingStatus, *, thread_id: str | None = None,
                   trace_id: str | None = None) -> None:
        self._exec(
            "UPDATE invoice_audit SET processing_status = %s, thread_id = COALESCE(%s, thread_id), "
            "trace_id = COALESCE(%s, trace_id) WHERE invoice_id = %s",
            (status.value, thread_id, trace_id, invoice_id),
        )

    def mark_failed(self, invoice_id: str, error: str) -> None:
        self._exec(
            "UPDATE invoice_audit SET processing_status = 'failed', error_message = %s, processed_at = now() "
            "WHERE invoice_id = %s",
            (error[:2000], invoice_id),
        )

    def invoices_in_status(self, *statuses: ProcessingStatus) -> list[dict[str, Any]]:
        return self._all(
            "SELECT invoice_id, file_name, file_path, file_type, file_checksum, thread_id, processing_status "
            "FROM invoice_audit WHERE processing_status = ANY(%s) ORDER BY detected_at",
            ([s.value for s in statuses],),
        )

    # ---------------------------------------------------- extraction/translation
    def save_extraction(self, invoice_id: str, extraction: ExtractionResult) -> None:
        self._exec(
            "UPDATE invoice_audit SET extraction_method = %s, raw_extracted_text = %s, page_count = %s "
            "WHERE invoice_id = %s",
            (extraction.method, extraction.raw_text, extraction.page_count, invoice_id),
        )

    def save_translation_and_fields(self, invoice_id: str, translation: TranslationResult,
                                    fields: InvoiceFields) -> None:
        extras = {**fields.extras, "translation_cached": translation.cached}
        with self._pool.connection() as conn, conn.transaction():
            conn.execute(
                f"""
                UPDATE invoice_audit SET
                    source_language = %s, translated_text = %s, translation_confidence = %s,
                    translation_method = %s, extracted_raw = %s,
                    {", ".join(f"{c} = %s" for c in _HEADER_COLUMNS)}
                WHERE invoice_id = %s
                """,
                (
                    translation.source_language, translation.translated_text,
                    round(translation.confidence, 3), translation.method.value, Jsonb(extras),
                    *[getattr(fields, c) for c in _HEADER_COLUMNS],
                    invoice_id,
                ),
            )
            conn.execute("DELETE FROM invoice_line_items WHERE invoice_id = %s", (invoice_id,))
            for item in fields.line_items:
                conn.execute(
                    "INSERT INTO invoice_line_items (invoice_id, line_number, item_code, description, "
                    "description_original, quantity, unit_price, line_total) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    (invoice_id, item.line_number, item.item_code, item.description, item.description_original,
                     item.quantity, item.unit_price, item.line_total),
                )

    def set_rai_flags(self, invoice_id: str, flags: list[RaiFlag]) -> None:
        self._exec(
            "UPDATE invoice_audit SET rai_flags = %s WHERE invoice_id = %s",
            (Jsonb([f.model_dump(mode="json") for f in flags]), invoice_id),
        )

    # -------------------------------------------------------------------- reads
    def get_invoice(self, invoice_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM invoice_audit WHERE invoice_id = %s", (invoice_id,))

    def load_fields(self, invoice_id: str) -> InvoiceFields:
        row = self.get_invoice(invoice_id)
        if row is None:
            raise LookupError(f"invoice {invoice_id} not found")
        items = self._all(
            "SELECT line_number, item_code, description, description_original, quantity, unit_price, line_total "
            "FROM invoice_line_items WHERE invoice_id = %s ORDER BY line_number",
            (invoice_id,),
        )
        extras = {k: v for k, v in (row.get("extracted_raw") or {}).items() if k != "translation_cached"}
        return InvoiceFields(
            **{c: row[c] for c in _HEADER_COLUMNS},
            line_items=[LineItem(**i) for i in items],
            extras=extras,
        )

    def latest_corrections(self, invoice_id: str) -> list[dict[str, Any]]:
        return self._all(
            "SELECT field_name, original_value, corrected_value, corrected_by, corrected_at "
            "FROM v_latest_corrections WHERE invoice_id = %s",
            (invoice_id,),
        )

    def rai_flags(self, invoice_id: str) -> list[RaiFlag]:
        row = self._one("SELECT rai_flags FROM invoice_audit WHERE invoice_id = %s", (invoice_id,))
        return [RaiFlag(**f) for f in (row or {}).get("rai_flags") or []]

    # ---------------------------------------------------------- validation runs
    def next_run_number(self, invoice_id: str) -> int:
        row = self._one(
            "SELECT COALESCE(MAX(run_number), 0) + 1 AS n FROM validation_runs WHERE invoice_id = %s", (invoice_id,)
        )
        return int(row["n"]) if row else 1

    def save_run(self, report: AuditReport, *, html: str, report_dir: str | None) -> int:
        payload = report.model_dump(mode="json")
        with self._pool.connection() as conn, conn.transaction():
            run = conn.execute(
                """
                INSERT INTO validation_runs (invoice_id, run_number, trigger, validation_status, recommendation,
                    recommendation_reason, missing_fields, validation_issues, summary, report_json, report_html,
                    report_dir)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING run_id
                """,
                (
                    report.invoice_id, report.run_number, report.trigger, report.validation_status.value,
                    report.recommendation.value, "; ".join(report.recommendation_reasons),
                    Jsonb(report.missing_fields), Jsonb(payload["validation_issues"]), report.summary,
                    Jsonb(payload), html, report_dir,
                ),
            ).fetchone()
            run_id = int(run["run_id"])
            for d in report.discrepancies:
                conn.execute(
                    """
                    INSERT INTO discrepancies (invoice_id, run_id, discrepancy_type, field_name, line_number,
                        item_code, invoice_value, erp_value, deviation_pct, severity, message)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (report.invoice_id, run_id, d.discrepancy_type, d.field_name, d.line_number, d.item_code,
                     d.invoice_value, d.erp_value, d.deviation_pct, d.severity.value, d.message),
                )
            conn.execute(
                """
                UPDATE invoice_audit SET validation_status = %s, recommendation = %s, recommendation_reason = %s
                WHERE invoice_id = %s
                """,
                (report.validation_status.value, report.recommendation.value,
                 "; ".join(report.recommendation_reasons), report.invoice_id),
            )
        return run_id

    def finalize(self, invoice_id: str, *, decision: str | None, decided_by: str,
                 status: ProcessingStatus = ProcessingStatus.COMPLETED) -> None:
        self._exec(
            """
            UPDATE invoice_audit SET processing_status = %s, final_decision = %s, decided_by = %s,
                   decided_at = CASE WHEN %s::text IS NULL THEN NULL ELSE now() END,
                   processed_at = now(), error_message = NULL
            WHERE invoice_id = %s
            """,
            (status.value, decision, decided_by if decision else None, decision, invoice_id),
        )

    def latest_run(self, invoice_id: str) -> dict[str, Any] | None:
        return self._one(
            "SELECT run_id, run_number, recommendation, summary, report_json FROM validation_runs "
            "WHERE invoice_id = %s ORDER BY run_number DESC LIMIT 1",
            (invoice_id,),
        )

    # ------------------------------------------------------------------ feedback
    def insert_feedback(self, invoice_id: str, *, feedback_type: str, field_name: str,
                        original_value: str | None, corrected_value: str | None, comment: str | None,
                        corrected_by: str) -> int:
        row = self._one(
            "INSERT INTO human_feedback (invoice_id, feedback_type, field_name, original_value, corrected_value, "
            "comment, corrected_by) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (invoice_id, feedback_type, field_name, original_value, corrected_value, comment, corrected_by),
        )
        return int(row["id"])

    def mark_feedback_revalidated(self, ids: list[int]) -> None:
        if ids:
            self._exec("UPDATE human_feedback SET revalidated = TRUE WHERE id = ANY(%s)", (ids,))

    # ------------------------------------------------------------------ indexing
    def mark_indexed(self, invoice_id: str) -> None:
        self._exec("UPDATE invoice_audit SET indexed_at = %s WHERE invoice_id = %s",
                   (datetime.now(UTC), invoice_id))

    def indexable_invoice_ids(self) -> list[str]:
        rows = self._all(
            "SELECT invoice_id::text AS invoice_id FROM invoice_audit "
            "WHERE raw_extracted_text IS NOT NULL ORDER BY detected_at"
        )
        return [r["invoice_id"] for r in rows]

    def index_material(self, invoice_id: str) -> dict[str, Any]:
        invoice = self.get_invoice(invoice_id)
        if invoice is None:
            raise LookupError(f"invoice {invoice_id} not found")
        return {"invoice": invoice, "fields": self.load_fields(invoice_id), "latest_run": self.latest_run(invoice_id)}

    # ------------------------------------------------- structured question routes
    def count_invoices(self, *, recommendation: str | None = None, status: str | None = None,
                       vendor: str | None = None) -> int:
        row = self._one(
            """
            SELECT count(*) AS n FROM invoice_audit
            WHERE (%(rec)s::text IS NULL OR COALESCE(final_decision, recommendation) = %(rec)s)
              AND (%(status)s::text IS NULL OR processing_status = %(status)s)
              AND (%(vendor)s::text IS NULL OR vendor_name ILIKE '%%' || %(vendor)s || '%%')
            """,
            {"rec": recommendation, "status": status, "vendor": vendor},
        )
        return int(row["n"]) if row else 0

    def list_invoices(self, *, recommendation: str | None = None, vendor: str | None = None,
                      limit: int = 20) -> list[dict[str, Any]]:
        return self._all(
            """
            SELECT invoice_number, vendor_name, invoice_date, currency, total_amount, recommendation,
                   final_decision, processing_status
            FROM invoice_audit
            WHERE (%(rec)s::text IS NULL OR COALESCE(final_decision, recommendation) = %(rec)s)
              AND (%(vendor)s::text IS NULL OR vendor_name ILIKE '%%' || %(vendor)s || '%%')
            ORDER BY detected_at DESC LIMIT %(limit)s
            """,
            {"rec": recommendation, "vendor": vendor, "limit": limit},
        )

    def invoice_numbers(self) -> list[dict[str, Any]]:
        return self._all(
            "SELECT invoice_id::text AS invoice_id, invoice_number, vendor_name FROM invoice_audit "
            "WHERE invoice_number IS NOT NULL"
        )

    def invoice_summary(self, invoice_id: str) -> dict[str, Any] | None:
        return self._one(
            """
            SELECT i.invoice_number, i.vendor_name, i.po_number, i.invoice_date, i.currency, i.total_amount,
                   i.recommendation, i.final_decision, i.processing_status, i.translation_confidence,
                   i.source_language,
                   (SELECT count(*) FROM discrepancies d WHERE d.run_id =
                       (SELECT max(run_id) FROM validation_runs r WHERE r.invoice_id = i.invoice_id)) AS discrepancies
            FROM invoice_audit i WHERE i.invoice_id = %s
            """,
            (invoice_id,),
        )
