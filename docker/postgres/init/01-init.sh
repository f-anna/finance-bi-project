#!/bin/bash
# Runs once, on the first start of the container (empty data volume).
# Creates the layer schemas and a read-only role for Power BI.
set -euo pipefail

psql -v ON_ERROR_STOP=1 \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v pbi_pw="$POWERBI_PASSWORD" -v owner="$POSTGRES_USER" <<'EOSQL'
-- layers: landing = files on disk, raw -> stage -> dwh -> mart in the database
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS stage;
CREATE SCHEMA IF NOT EXISTS dwh;
CREATE SCHEMA IF NOT EXISTS mart;

COMMENT ON SCHEMA raw   IS 'Source data loaded as-is (text columns + load metadata)';
COMMENT ON SCHEMA stage IS 'Cleaned, typed, unified data (dbt staging + intermediate)';
COMMENT ON SCHEMA dwh   IS 'Star schema: dimensions and facts (dbt)';
COMMENT ON SCHEMA mart  IS 'Report tables for Power BI (dbt + ML forecast)';

-- read-only reporting role used by Power BI
CREATE ROLE powerbi LOGIN PASSWORD :'pbi_pw';
GRANT CONNECT ON DATABASE :"DBNAME" TO powerbi;
GRANT USAGE ON SCHEMA dwh, mart TO powerbi;
GRANT SELECT ON ALL TABLES IN SCHEMA dwh, mart TO powerbi;
-- tables that dbt (running as the owner) creates later are readable too
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner" IN SCHEMA dwh, mart
  GRANT SELECT ON TABLES TO powerbi;
EOSQL
