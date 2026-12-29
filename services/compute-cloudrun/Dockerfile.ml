# Heavy ML variant (4 GiB Cloud Run tier) with CPU PyTorch + Chronos + TimesFM.
# Deploy with:
#   gcloud run deploy alphaloop-compute-ml \
#     --source services/compute-cloudrun --region asia-southeast1 \
#     --memory 4Gi --cpu 2 --timeout 300 --min-instances 0 --max-instances 1
FROM python:3.11-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.6.0 \
    && pip install --no-cache-dir transformers==4.50.3 chronos-forecasting

COPY app ./app

RUN useradd --create-home --uid 10001 app \
    && chown -R app:app /app
USER app

ENV PORT=8080 \
    OMP_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=2 \
    MKL_NUM_THREADS=2 \
    HF_HOME=/tmp/huggingface \
    PYTHONUNBUFFERED=1

EXPOSE 8080

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1"]
