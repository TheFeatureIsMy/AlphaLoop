FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir fastapi==0.115.12 uvicorn[standard]==0.34.0 pydantic==2.11.3
# Install TradingAgents from upstream repository when building the sidecar image:
# RUN pip install --no-cache-dir git+https://github.com/TauricResearch/TradingAgents.git
COPY server.py /app/server.py
EXPOSE 8910
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8910"]
