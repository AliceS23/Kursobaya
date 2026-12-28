# Команды для скриншотов из терминала

Всё выполняется в терминале ВМ из каталога проекта:

```bash
cd "/home/alya/Загрузки/Курсовая/prototype"
```

Советы перед съёмкой:
- разверните окно терминала на весь экран (чтобы длинные строки не переносились);
- выполните `clear` и начинайте с чистой доски — на скриншоте будет видна сама команда и её вывод;
- для скриншота области: `Shift+Print` (GNOME), для всего экрана — `Print`;
- если терминал в ZCode — используйте его штатное контекстное меню скриншота или то же `Shift+Print`.

---

## 1. Статус контейнеров → `term_docker_compose_ps`

```bash
clear
sudo docker compose ps
```
Ожидаемо: таблица из 8 контейнеров; у postgres, clickhouse, sales, stock, fulfillment, gateway —
`Up ... (healthy)`; etl, grafana — `Up`.

---

## 2. Демо-сценарий → `term_demo_scenario`

```bash
clear
python3 scripts/demo_scenario.py
```
Ожидаемо: 27 строк `[OK ]` и в конце `ДЕМО-СЦЕНАРИЙ ПРОЙДЕН`.
(Каждый запуск добавляет в БД 2 новых заказа — это нормально.)

---

## 3. Unit-тесты ETL → `term_pytest`

```bash
clear
sudo docker compose exec -T etl python -m pytest etl/tests -q
```
Ожидаемо: строка из точек и `25 passed in ...s`.

---

## 4. Один цикл ETL → `term_etl_once`

```bash
clear
sudo docker compose exec -T etl python -m etl.main --once
```
Ожидаемо: 9 строк `etl ... ok` и `run ... finished: 9 ok, 0 not ok`.
В инкрементальном цикле без изменений у сущностей `fetched=0 loaded=0` — это нормально;
если перед этим запустить `demo_scenario.py`, у `sales.orders`, `stock.reservations`,
`fulfillment.jobs` появятся ненулевые fetched (так убедительнее).

---

## 5. Живая проверка Circuit Breaker → `term_cb_live`

Одна команда — скрипт сам останавливает `sales`, запускает 8 циклов ETL, ждёт открытия
breaker-а, возвращает `sales` и печатает таблицу + журнал событий:

```bash
clear
sudo bash scripts/demo_circuit_breaker.sh
```

Что произойдёт (займёт ~1–1,5 минуты):
1) `sales` остановлен; 2) 8 циклов ETL в одном процессе (порог 3, окно 8 с, шаг 3 с);
3) скрипт ждёт, пока пройдут первые циклы с недоступным источником; 4) возвращает `sales`;
5) печатает таблицу циклов; 6) печатает последние событий из `ias.etl_cb_events`.

Ожидаемое (точные номера циклов зависят от длительности сбойных циклов):

```
цикл breaker   sales                             stock     fulfillment   ok/не ok
-------------------------------------------------------------------------------
1    open      failed x3                         ok x4     ok x2         6/3
2    open      failed x3                         ok x4     ok x2         6/3
3    open      failed, skipped_circuit_open x2   ok x4     ok x2         6/3
4    open      skipped_circuit_open x3           ok x4     ok x2         6/3
5    closed    ok x3                             ok x4     ok x2         9/0
...
```

Ключевое, что нужно показать преподавателю:
- в первой строке breaker стал `open` после 3 исчерпанных retry-циклов;
- пока `sales` недоступен, его сущности получают `failed` и `skipped_circuit_open`,
  а `stock` и `fulfillment` при этом `ok` (источник не блокирует остальные);
- после возврата `sales` breaker `closed`, все `ok`;
- в журнале `ias.etl_cb_events` три события: `closed->open`, `open->half_open`,
  `half_open->closed` (может быть и `half_open->open` — если пробный запрос пришёлся
  на ещё не поднявшийся сервис).

### Резервный вариант — вручную из двух терминалов

Если хочется показать по шагам — делайте паузу с запасом (не меньше 12 с, цикл сбоя
может идти до ~35 с), иначе `sales` поднимется посреди цикла и счётчик сбоев сбросится:

```bash
# терминал 1
sudo docker stop flower-sales
# терминал 2
sudo docker exec -e CB_FAILURE_THRESHOLD=3 -e CB_RECOVERY_TIMEOUT=8 \
  -e CB_N_CYCLES=8 -e CB_CYCLE_SLEEP=3 flower-etl \
  python /app/scripts/cb_live_check.py
# терминал 1, после того как в таблице появились 2–3 строки:
sudo docker start flower-sales
```

### Журнал событий отдельной командой

```bash
export CH_ETL_PASS=$(grep ^CLICKHOUSE_ETL_PASSWORD .env | cut -d= -f2-)
sudo docker exec flower-clickhouse clickhouse-client --user etl_user \
  --password "$CH_ETL_PASS" --database ias -q \
  "SELECT formatDateTime(ts, '%Y-%m-%d %H:%i:%S') AS ts, source, event, detail FROM ias.etl_cb_events ORDER BY ts DESC LIMIT 3"
```

---

## 5а. ER-схема из самой базы (опционально)

```bash
python3 scripts/export_er_from_db.py
```
Ожидаемо: три строки `sales_db: tables=4 ...`, `stock_db: tables=4 ...`,
`fulfillment_db: tables=4 ...` и файлы в `docs/figures/er_from_db/`
(`er_*.png`, `er_*.mmd`, `schema_snapshot.md`).

---

## 6. Дополнительно: показать базы PostgreSQL (для скриншотов «БД»)

```bash
# таблицы во всех трёх БД
for db in sales_db stock_db fulfillment_db; do
  echo "=== $db ==="
  sudo docker exec flower-postgres psql -U postgres -d $db -c '\dt'
done

# примеры данных
sudo docker exec flower-postgres psql -U postgres -d sales_db \
  -c "SELECT order_id, channel, status, total_amount FROM orders ORDER BY order_id DESC LIMIT 5;"
sudo docker exec flower-postgres psql -U postgres -d stock_db \
  -c "SELECT batch_id, material_id, quality_status, planned_qty FROM batches ORDER BY batch_id DESC LIMIT 5;"
sudo docker exec flower-postgres psql -U postgres -d fulfillment_db \
  -c "SELECT job_id, order_id, status, courier_type FROM fulfillment_jobs ORDER BY job_id DESC LIMIT 5;"

# изоляция ролей: вторая команда должна упасть с permission denied
sudo docker exec flower-postgres psql -U sales_user -d sales_db -tAc "SELECT count(*) FROM orders;"
sudo docker exec flower-postgres psql -U sales_user -d stock_db -c "SELECT 1;"
```

---

## 7. Дополнительно: показать витрины ClickHouse

```bash
export CH_ETL_PASS=$(grep ^CLICKHOUSE_ETL_PASSWORD .env | cut -d= -f2-)
ch() { sudo docker exec flower-clickhouse clickhouse-client --user etl_user \
  --password "$CH_ETL_PASS" --database ias -q "$1"; }

ch "SELECT name, total_rows FROM system.tables WHERE database='ias' AND engine LIKE '%MergeTree%' ORDER BY name FORMAT PrettyCompact"
ch "SELECT month, orders, revenue FROM ias.v_sales_monthly ORDER BY month DESC LIMIT 6 FORMAT PrettyCompact"
ch "SELECT * FROM ias.v_nps_summary ORDER BY month DESC LIMIT 4 FORMAT PrettyCompact"
ch "SELECT segment, count() AS customers FROM ias.v_rfm GROUP BY segment ORDER BY customers DESC FORMAT PrettyCompact"
ch "SELECT source, entity, last_status, last_data_load_at, last_data_rows FROM ias.v_etl_freshness ORDER BY source, entity FORMAT PrettyCompact"
```
(Функция `ch` живёт в текущей сессии терминала; можно копировать и отдельные команды
в одну строку, подставив пароль из `.env`.)

---

## 8. Если нужен «эталон» вывода без пересъёмки

Реальные выводы команд сохранены в `docs/screenshots/logs/*.txt`:
`demo_scenario.txt`, `pytest.txt`, `docker_compose_ps.txt`, `etl_once.txt`, `cb_live.txt`.
Терминальные картинки пересобираются из них командой:

```bash
python3 scripts/build_terminal_shots.py
```
