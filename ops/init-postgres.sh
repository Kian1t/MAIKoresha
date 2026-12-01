#!/bin/sh
(
set -eu
: "${PGPASSWORD:?Set the application role password in the instance env file}"
export CLUB_INSTANCE=main
if [ "${CLUB_DEMO:-0}" = 1 ]; then CLUB_INSTANCE=demo; fi
psql -v ON_ERROR_STOP=1 --username postgres --dbname postgres <<'SQL'
\getenv app_role PGUSER
\getenv app_db PGDATABASE
\getenv app_password PGPASSWORD
\getenv instance CLUB_INSTANCE
CREATE ROLE :"app_role" LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE DATABASE :"app_db" OWNER :"app_role" ENCODING 'UTF8';
REVOKE CONNECT ON DATABASE :"app_db" FROM PUBLIC;
ALTER DATABASE :"app_db" SET maikoresha.instance TO :'instance';
SQL
)
