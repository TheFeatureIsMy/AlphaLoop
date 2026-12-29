FROM python:3.11-slim

WORKDIR /app

# libgomp1 is required by LightGBM on Linux x86_64/arm64
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

RUN useradd --create-home --uid 10001 app \
    && chown -R app:app /app
USER app

ENV PORT=8080 \
    OMP_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=2 \
    MKL_NUM_THREADS=2 \
    PYTHONUNBUFFERED=1

EXPOSE 8080

# Cloud Run injects $PORT (default 8080); shell form expands it cleanly at runtime.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1"]
