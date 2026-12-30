FROM python:3.11-slim

ARG INSTALL_AI_DEPS=true
ARG INSTALL_TRADINGAGENTS=true
ARG INSTALL_HEAVY_ML=false
ARG INSTALL_AGY_CLI=true

WORKDIR /app

# libgomp1 is required by LightGBM; curl & ca-certificates cover Antigravity CLI install
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install Google Antigravity CLI (`agy`) into /usr/local/bin when enabled
RUN if [ "$INSTALL_AGY_CLI" = "true" ]; then \
      curl -fsSL https://antigravity.google/cli/install.sh | bash -s -- --dir /usr/local/bin \
      && rm -rf /root/.cache/antigravity \
      && chmod 0755 /usr/local/bin/agy; \
    fi

COPY requirements.txt requirements-ai.txt requirements-ml.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && if [ "$INSTALL_AI_DEPS" = "true" ]; then pip install --no-cache-dir -r requirements-ai.txt; fi \
    && if [ "$INSTALL_TRADINGAGENTS" = "true" ]; then pip install --no-cache-dir tradingagents || true; fi \
    && if [ "$INSTALL_HEAVY_ML" = "true" ]; then \
         grep -v '^pyqlib' requirements-ml.txt > /tmp/req-ml.txt \
         && pip install --no-cache-dir -r /tmp/req-ml.txt \
         && rm -f /tmp/req-ml.txt; \
       fi

COPY docker-entrypoint.sh /usr/local/bin/alphaloop-entrypoint.sh
RUN chmod +x /usr/local/bin/alphaloop-entrypoint.sh

COPY . .

RUN useradd --create-home --uid 10001 app \
    && mkdir -p /var/lib/alphaloop/tenants /var/lib/alphaloop/tenants/cli-homes /freqtrade/user_data \
    && chown -R app:app /app /var/lib/alphaloop /freqtrade \
    && chmod 0755 /var/lib/alphaloop/tenants \
    && chmod 0700 /var/lib/alphaloop/tenants/cli-homes
ENV ALPHALOOP_CLI_HOME_ROOT=/var/lib/alphaloop/tenants/cli-homes
USER app

EXPOSE 8000

ENTRYPOINT ["/usr/local/bin/alphaloop-entrypoint.sh"]
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
