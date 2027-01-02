FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir fastapi==0.115.12 uvicorn[standard]==0.34.0 pydantic==2.11.3 numpy pandas torch --extra-index-url https://download.pytorch.org/whl/cpu
COPY server.py /app/server.py
EXPOSE 8920
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8920"]
