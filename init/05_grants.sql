-- Least-privilege grants. These are what make the service boundaries real:
--   * agent_rw cannot read the erp schema, so ERP data can only come through mock-erp's HTTP API
--   * ui_ro can only read the audit schema, so every change goes through the agent
--   * nobody can UPDATE or DELETE a human correction (append-only audit trail)

-- mock-erp ------------------------------------------------------------------
GRANT USAGE  ON SCHEMA erp TO erp_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA erp TO erp_ro;

-- agent ---------------------------------------------------------------------
GRANT USAGE ON SCHEMA audit TO agent_rw;
GRANT SELECT, INSERT, UPDATE ON audit.invoice_audit, audit.validation_runs TO agent_rw;
GRANT SELECT, INSERT, UPDATE, DELETE ON audit.invoice_line_items TO agent_rw;   -- replaced on re-extraction only
GRANT SELECT, INSERT ON audit.discrepancies, audit.file_events TO agent_rw;
GRANT SELECT, INSERT ON audit.human_feedback TO agent_rw;
GRANT UPDATE (revalidated) ON audit.human_feedback TO agent_rw;                -- column-level: values are immutable
GRANT SELECT ON audit.v_latest_corrections TO agent_rw;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA audit TO agent_rw;

-- streamlit-ui --------------------------------------------------------------
GRANT USAGE  ON SCHEMA audit TO ui_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA audit TO ui_ro;
