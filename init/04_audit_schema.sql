-- Audit schema: the business record of every invoice the system has seen.
-- Written only by the agent service, read by the streamlit-ui service.
--
-- Design rules (see docs/data-architecture.md):
--   * the invoice binary is never stored here, only its path and checksum
--   * the complete raw extracted text is retained (OCR is never repeated)
--   * line items are rows, not arrays or JSON
--   * money is NUMERIC, dates are DATE / TIMESTAMPTZ
--   * human corrections are INSERTs into human_feedback, never UPDATEs of extracted values

CREATE TABLE audit.invoice_audit (
    invoice_id             UUID          PRIMARY KEY,

    -- file reference (the file itself stays on the volume)
    file_name              VARCHAR(255)  NOT NULL,
    file_path              VARCHAR(512)  NOT NULL,
    file_checksum          VARCHAR(64)   NOT NULL UNIQUE,     -- sha256, detects reprocessing
    file_type              VARCHAR(16)   NOT NULL,            -- pdf | docx | image | unsupported
    file_size_bytes        BIGINT,

    -- lifecycle
    processing_status      VARCHAR(32)   NOT NULL DEFAULT 'detected',
        -- detected | processing | awaiting_review | completed | failed
    error_message          TEXT,

    -- extraction
    extraction_method      VARCHAR(32),                       -- pdfplumber | docx | tesseract | pdf_ocr
    raw_extracted_text     TEXT,                              -- full text, pre-translation
    page_count             INTEGER,

    -- translation
    source_language        VARCHAR(8),
    translated_text        TEXT,
    translation_confidence NUMERIC(4,3),
    translation_method     VARCHAR(32),                       -- llm | glossary_fallback | not_required

    -- structured fields (typed because we filter, sort and sum on them)
    invoice_number         VARCHAR(64),
    vendor_name            VARCHAR(255),
    po_number              VARCHAR(64),
    invoice_date           DATE,
    due_date               DATE,
    currency               CHAR(3),
    subtotal_amount        NUMERIC(14,2),
    tax_rate               NUMERIC(6,3),
    tax_amount             NUMERIC(14,2),
    total_amount           NUMERIC(14,2),
    extracted_raw          JSONB         NOT NULL DEFAULT '{}'::jsonb,  -- variable leftovers

    -- outcome of the latest validation run
    validation_status      VARCHAR(32),                       -- passed | partial | failed
    recommendation         VARCHAR(32),                       -- approve | review | reject
    recommendation_reason  TEXT,
    final_decision         VARCHAR(32),                       -- approve | reject (system or human)
    decided_by             VARCHAR(128),
    decided_at             TIMESTAMPTZ,

    -- Responsible-AI findings (prompt injection in documents, PII, ...)
    rai_flags              JSONB         NOT NULL DEFAULT '[]'::jsonb,

    -- links to agent state and observability
    thread_id              VARCHAR(128),                      -- latest langgraph thread
    trace_id               VARCHAR(64),                       -- langfuse trace
    indexed_at             TIMESTAMPTZ,                       -- last time written to Qdrant

    detected_at            TIMESTAMPTZ   NOT NULL DEFAULT now(),
    processed_at           TIMESTAMPTZ,

    CONSTRAINT chk_processing_status CHECK (processing_status IN
        ('detected','processing','awaiting_review','completed','failed')),
    CONSTRAINT chk_recommendation CHECK (recommendation IS NULL OR recommendation IN ('approve','review','reject')),
    CONSTRAINT chk_final_decision CHECK (final_decision IS NULL OR final_decision IN ('approve','reject')),
    CONSTRAINT chk_translation_confidence CHECK (translation_confidence IS NULL OR translation_confidence BETWEEN 0 AND 1)
);

CREATE INDEX idx_invoice_vendor          ON audit.invoice_audit (vendor_name);
CREATE INDEX idx_invoice_date            ON audit.invoice_audit (invoice_date);
CREATE INDEX idx_invoice_recommendation  ON audit.invoice_audit (recommendation);
CREATE INDEX idx_invoice_status          ON audit.invoice_audit (processing_status);
CREATE INDEX idx_invoice_number          ON audit.invoice_audit (invoice_number);


CREATE TABLE audit.invoice_line_items (
    id                   BIGSERIAL     PRIMARY KEY,
    invoice_id           UUID          NOT NULL REFERENCES audit.invoice_audit(invoice_id) ON DELETE CASCADE,
    line_number          INTEGER       NOT NULL,
    item_code            VARCHAR(64),
    description          TEXT,                                -- English (translated)
    description_original TEXT,                                -- as written on the invoice
    quantity             NUMERIC(12,3),
    unit_price           NUMERIC(14,4),
    line_total           NUMERIC(14,2),
    UNIQUE (invoice_id, line_number)
);


-- Every validation pass (initial and after each human correction) is kept.
CREATE TABLE audit.validation_runs (
    run_id                BIGSERIAL    PRIMARY KEY,
    invoice_id            UUID         NOT NULL REFERENCES audit.invoice_audit(invoice_id) ON DELETE CASCADE,
    run_number            INTEGER      NOT NULL,
    trigger               VARCHAR(32)  NOT NULL,              -- initial | human_correction
    validation_status     VARCHAR(32)  NOT NULL,
    recommendation        VARCHAR(32)  NOT NULL,
    recommendation_reason TEXT,
    missing_fields        JSONB        NOT NULL DEFAULT '[]'::jsonb,
    validation_issues     JSONB        NOT NULL DEFAULT '[]'::jsonb,
    summary               TEXT,                               -- narrative from the reporting agent
    report_json           JSONB        NOT NULL,              -- machine-readable report
    report_html           TEXT,                               -- human-readable report
    report_dir            VARCHAR(512),                       -- copies on the file volume
    created_at            TIMESTAMPTZ  NOT NULL DEFAULT now(),
    UNIQUE (invoice_id, run_number)
);


-- One row per mismatched field, with both values and the deviation.
CREATE TABLE audit.discrepancies (
    id                BIGSERIAL     PRIMARY KEY,
    invoice_id        UUID          NOT NULL REFERENCES audit.invoice_audit(invoice_id) ON DELETE CASCADE,
    run_id            BIGINT        NOT NULL REFERENCES audit.validation_runs(run_id) ON DELETE CASCADE,
    discrepancy_type  VARCHAR(48)   NOT NULL,                 -- unit_price_mismatch | quantity_mismatch | ...
    field_name        VARCHAR(64)   NOT NULL,
    line_number       INTEGER,
    item_code         VARCHAR(64),
    invoice_value     TEXT,
    erp_value         TEXT,
    deviation_pct     NUMERIC(8,4),
    severity          VARCHAR(16)   NOT NULL,
    message           TEXT,
    detected_at       TIMESTAMPTZ   NOT NULL DEFAULT now(),
    CONSTRAINT chk_severity CHECK (severity IN ('info','low','medium','high','critical'))
);
CREATE INDEX idx_discrepancies_invoice ON audit.discrepancies (invoice_id);
CREATE INDEX idx_discrepancies_run     ON audit.discrepancies (run_id);


-- Append-only record of every human action. Original extracted values are never overwritten.
CREATE TABLE audit.human_feedback (
    id               BIGSERIAL     PRIMARY KEY,
    invoice_id       UUID          NOT NULL REFERENCES audit.invoice_audit(invoice_id) ON DELETE CASCADE,
    feedback_type    VARCHAR(32)   NOT NULL DEFAULT 'correction',  -- correction | review_decision
    field_name       VARCHAR(64)   NOT NULL,
    original_value   TEXT,
    corrected_value  TEXT,
    comment          TEXT,
    corrected_by     VARCHAR(128)  NOT NULL,
    corrected_at     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    revalidated      BOOLEAN       NOT NULL DEFAULT FALSE,
    CONSTRAINT chk_feedback_type CHECK (feedback_type IN ('correction','review_decision'))
);
CREATE INDEX idx_feedback_invoice ON audit.human_feedback (invoice_id, corrected_at);


-- Every file the monitor sees, including duplicates and failures.
CREATE TABLE audit.file_events (
    id             BIGSERIAL     PRIMARY KEY,
    invoice_id     UUID          REFERENCES audit.invoice_audit(invoice_id) ON DELETE CASCADE,
    file_name      VARCHAR(255)  NOT NULL,
    file_path      VARCHAR(512)  NOT NULL,
    file_checksum  VARCHAR(64),
    event_type     VARCHAR(32)   NOT NULL,   -- detected | duplicate_skipped | unsupported | processed | failed
    detail         TEXT,
    created_at     TIMESTAMPTZ   NOT NULL DEFAULT now()
);
CREATE INDEX idx_file_events_checksum ON audit.file_events (file_checksum);


-- Convenience view for the dashboard: latest correction per field.
CREATE VIEW audit.v_latest_corrections AS
SELECT DISTINCT ON (invoice_id, field_name)
       invoice_id, field_name, original_value, corrected_value, corrected_by, corrected_at
FROM audit.human_feedback
WHERE feedback_type = 'correction'
ORDER BY invoice_id, field_name, corrected_at DESC, id DESC;
