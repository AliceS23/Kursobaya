#!/usr/bin/env bash
# Инициализация ClickHouse: база ias, пользователи etl_user (RW) и grafana_ro (RO).
set -euo pipefail

: "${CLICKHOUSE_ETL_PASSWORD:?CLICKHOUSE_ETL_PASSWORD is required}"
: "${CLICKHOUSE_RO_PASSWORD:?CLICKHOUSE_RO_PASSWORD is required}"

client() {
    clickhouse-client --host 127.0.0.1 --multiquery --query "$1"
}

client "CREATE DATABASE IF NOT EXISTS ias;"

client "CREATE USER IF NOT EXISTS etl_user IDENTIFIED WITH sha256_password BY '${CLICKHOUSE_ETL_PASSWORD}';"
client "CREATE USER IF NOT EXISTS grafana_ro IDENTIFIED WITH sha256_password BY '${CLICKHOUSE_RO_PASSWORD}';"

client "GRANT ALL ON ias.* TO etl_user;"
client "GRANT SELECT ON ias.* TO grafana_ro;"
client "GRANT SHOW DATABASES ON *.* TO grafana_ro;"
client "GRANT SHOW TABLES ON ias.* TO grafana_ro;"

echo "[clickhouse-init] database ias and users etl_user/grafana_ro created"
