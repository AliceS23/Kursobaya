#!/usr/bin/env bash
# Живая демонстрация Circuit Breaker на стенде (один запуск, без ручной синхронизации).
#
# Что делает:
#   1) останавливает sales (имитация недоступности источника);
#   2) запускает 8 циклов ETL в одном процессе (cb_live_check.py);
#   3) ждёт, пока в выводе появится первая строка (breaker открылся, цикл 1 завершён);
#   4) возвращает sales и ждёт, пока он снова начнёт отвечать через шлюз;
#   5) дожидается окончания скрипта, печатает таблицу циклов и журнал ias.etl_cb_events.
#
# Запуск (из каталога prototype):
#     sudo bash scripts/demo_circuit_breaker.sh
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 1

LOG="${CB_LOG:-/tmp/cb_live.log}"
N_CYCLES="${CB_N_CYCLES:-8}"
SLEEP="${CB_CYCLE_SLEEP:-3}"
THRESHOLD="${CB_FAILURE_THRESHOLD:-3}"
RECOVERY="${CB_RECOVERY_TIMEOUT:-8}"

get_pass() {  # пароль ETL-пользователя ClickHouse из .env
  grep -m1 '^CLICKHOUSE_ETL_PASSWORD=' .env | cut -d= -f2-
}

sales_answers() {  # отвечает ли sales через шлюз
  python3 - <<'EOF' >/dev/null 2>&1
import urllib.request
urllib.request.urlopen("http://127.0.0.1:8080/api/v1/sales/products?limit=1", timeout=2)
EOF
}

echo "1) Останавливаю sales (недоступность источника)"
sudo docker stop flower-sales >/dev/null

echo "2) Запускаю $N_CYCLES циклов ETL: порог=$THRESHOLD, окно=${RECOVERY}с, шаг=${SLEEP}с"
rm -f "$LOG"
sudo docker exec -e CB_FAILURE_THRESHOLD="$THRESHOLD" -e CB_RECOVERY_TIMEOUT="$RECOVERY" \
  -e CB_N_CYCLES="$N_CYCLES" -e CB_CYCLE_SLEEP="$SLEEP" flower-etl \
  python /app/scripts/cb_live_check.py >"$LOG" 2>&1 &
EXEC_PID=$!

echo "3) Жду два первых цикла с недоступным sales (первый идёт до ~35 с)..."
# возвращаем источник ПОСЛЕ завершения второго цикла, чтобы не было гонки посреди цикла
for _ in $(seq 1 300); do
  n=$(grep -c '^[0-9]' "$LOG" 2>/dev/null || true)
  [ "${n:-0}" -ge 2 ] && break
  kill -0 "$EXEC_PID" 2>/dev/null || break
  sleep 0.5
done

echo "4) Возвращаю sales"
sudo docker start flower-sales >/dev/null
for _ in $(seq 1 60); do
  sales_answers && break
  sleep 0.5
done

wait "$EXEC_PID" 2>/dev/null
echo "5) Результат (таблица по циклам):"
cat "$LOG"

echo
echo "6) Журнал событий breaker-а (ClickHouse, ias.etl_cb_events):"
CH_PASS="$(get_pass)"
sudo docker exec flower-clickhouse clickhouse-client --user etl_user --password "$CH_PASS" \
  --database ias -q \
  "SELECT formatDateTime(ts, '%Y-%m-%d %H:%i:%S') AS ts, source, event, detail FROM ias.etl_cb_events ORDER BY ts DESC LIMIT 3"
