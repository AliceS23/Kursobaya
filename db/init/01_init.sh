#!/usr/bin/env bash
# Инициализация PostgreSQL: три базы, три роли, схемы и тестовые данные.
# Выполняется один раз при первом запуске контейнера postgres.
set -euo pipefail

: "${POSTGRES_USER:=postgres}"
: "${SALES_DB_PASSWORD:?SALES_DB_PASSWORD is required}"
: "${STOCK_DB_PASSWORD:?STOCK_DB_PASSWORD is required}"
: "${FULFILLMENT_DB_PASSWORD:?FULFILLMENT_DB_PASSWORD is required}"

psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres <<SQL
CREATE ROLE sales_user LOGIN PASSWORD '${SALES_DB_PASSWORD}';
CREATE ROLE stock_user LOGIN PASSWORD '${STOCK_DB_PASSWORD}';
CREATE ROLE fulfillment_user LOGIN PASSWORD '${FULFILLMENT_DB_PASSWORD}';

CREATE DATABASE sales_db OWNER sales_user;
CREATE DATABASE stock_db OWNER stock_user;
CREATE DATABASE fulfillment_db OWNER fulfillment_user;
SQL

init_service_db() {
    local svc="$1"
    local db="${svc}_db"
    local role="${svc}_user"

    psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$db" -f "/sql/${svc}_schema.sql"

    if [ -f "/sql/${svc}_seed.sql" ]; then
        echo "[init] loading seed data into ${db}"
        psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$db" -f "/sql/${svc}_seed.sql"
    fi

    # Роли имеют доступ только к своей БД; права на таблицы/последовательности выданы явно.
    psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$db" <<SQL
REVOKE ALL ON DATABASE ${db} FROM PUBLIC;
GRANT CONNECT ON DATABASE ${db} TO ${role};
GRANT USAGE ON SCHEMA public TO ${role};
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO ${role};
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO ${role};
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ${role};
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO ${role};
SQL
}

init_service_db sales
init_service_db stock
init_service_db fulfillment

echo "[init] PostgreSQL initialization complete"
