FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    NAUTILUS_STORAGE_DIR=/var/lib/nautilus/strategies \
    NAUTILUS_CATALOG_DIR=/var/lib/nautilus/catalog

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl build-essential \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 10001 -s /bin/bash nautilus \
    && mkdir -p /var/lib/nautilus/strategies /var/lib/nautilus/catalog \
    && chown -R nautilus:nautilus /var/lib/nautilus

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY adapters.py catalog_ingest.py runtime_manager.py node_runner.py server.py /app/
RUN chown -R nautilus:nautilus /app

USER nautilus
EXPOSE 8900

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8900/health || exit 1

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8900"]
