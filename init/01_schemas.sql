-- One database, three schemas, clear ownership (see docs/data-architecture.md).
--   langgraph : agent working memory (checkpoints), tables created by PostgresSaver.setup()
--   erp       : master data, served ONLY through the mock-erp HTTP API
--   audit     : business record of every audit, written by the agent, read by the UI

CREATE SCHEMA IF NOT EXISTS erp;
CREATE SCHEMA IF NOT EXISTS audit;
-- The agent owns the langgraph schema so its checkpointer can create tables there.
CREATE SCHEMA IF NOT EXISTS langgraph AUTHORIZATION agent_rw;

-- Nobody gets implicit access through the public schema.
REVOKE ALL ON SCHEMA public FROM PUBLIC;
DO $$
BEGIN
  EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database());
  EXECUTE format('GRANT CONNECT ON DATABASE %I TO agent_rw, erp_ro, ui_ro', current_database());
END $$;

-- Each role resolves unqualified names to its own schema first.
ALTER ROLE agent_rw SET search_path = audit, langgraph;
ALTER ROLE erp_ro   SET search_path = erp;
ALTER ROLE ui_ro    SET search_path = audit;
