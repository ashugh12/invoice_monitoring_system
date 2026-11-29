#!/usr/bin/env bash
# Creates one least-privilege login role per service.
# Passwords come from env/postgres.env at container start, never from this file.
# Runs once, on first initialisation of an empty data volume.
set -eo pipefail  # no -u: the postgres entrypoint may source this file

: "${AGENT_DB_PASSWORD:?AGENT_DB_PASSWORD must be set in env/postgres.env}"
: "${ERP_DB_PASSWORD:?ERP_DB_PASSWORD must be set in env/postgres.env}"
: "${UI_DB_PASSWORD:?UI_DB_PASSWORD must be set in env/postgres.env}"

psql -v ON_ERROR_STOP=1 \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v agent_pw="$AGENT_DB_PASSWORD" \
     -v erp_pw="$ERP_DB_PASSWORD" \
     -v ui_pw="$UI_DB_PASSWORD" <<-'EOSQL'
  -- agent_rw : the only writer of application data (audit + langgraph schemas)
  CREATE ROLE agent_rw LOGIN PASSWORD :'agent_pw';
  -- erp_ro   : used by mock-erp, read-only on the erp schema
  CREATE ROLE erp_ro LOGIN PASSWORD :'erp_pw';
  -- ui_ro    : used by streamlit-ui, read-only on the audit schema
  CREATE ROLE ui_ro LOGIN PASSWORD :'ui_pw';
EOSQL
echo "[init] service roles created"
