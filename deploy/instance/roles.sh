#!/bin/bash
# Runs once, when the database is made. Three users: one that changes tables (updates only), one that works with records (the ERP),
# one that copies (backup).
set -euo pipefail
password() { tr -d '\n' < "/run/secrets/$1"; }
psql -v ON_ERROR_STOP=1 -U postgres -d erp \
  -v owner="$(password db_owner)" -v app="$(password db_app)" -v backup="$(password db_backup)" <<'SQL'
CREATE ROLE erp_owner LOGIN PASSWORD :'owner';
CREATE ROLE erp_app LOGIN PASSWORD :'app';
CREATE ROLE erp_backup LOGIN REPLICATION PASSWORD :'backup';
ALTER DATABASE erp OWNER TO erp_owner;
REVOKE ALL ON DATABASE erp FROM PUBLIC;
GRANT CONNECT ON DATABASE erp TO erp_app, erp_backup;
ALTER SCHEMA public OWNER TO erp_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO erp_app, erp_backup;
-- Tables of later updates get the same rights by themselves. No TRUNCATE, no change of a table or a trigger.
ALTER DEFAULT PRIVILEGES FOR ROLE erp_owner IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO erp_app;
ALTER DEFAULT PRIVILEGES FOR ROLE erp_owner IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO erp_app;
GRANT pg_read_all_data TO erp_backup;
GRANT EXECUTE ON FUNCTION pg_create_restore_point(text), pg_switch_wal() TO erp_backup;
ALTER ROLE erp_app SET lock_timeout = '20s';
ALTER ROLE erp_app SET idle_in_transaction_session_timeout = '5min';
SQL
# Copies over the network of this instance only, with a password.
echo "host replication erp_backup samenet scram-sha-256" >> "$PGDATA/pg_hba.conf"
