FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY services/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY services/app /app/app
COPY etl /app/etl
COPY scripts /app/scripts
COPY clickhouse/init /app/clickhouse/init

EXPOSE 8001 8002 8003

CMD ["python", "-c", "print('flower-ias app image: use service-specific command')"]
