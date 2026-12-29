# Standalone Cloud Run static preview for the bilingual AlphaLoop User Guide.
# Deploy via Antigravity one-click Cloud Run or:
#   gcloud run deploy alphaloop-docs --source docs/user-guide --region asia-southeast1 --allow-unauthenticated
FROM nginxinc/nginx-unprivileged:1.27-alpine

ENV PORT=8080 \
    NGINX_ENVSUBST_OUTPUT_DIR=/etc/nginx/conf.d

COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY index.html /usr/share/nginx/html/index.html
COPY assets /usr/share/nginx/html/assets
COPY content /usr/share/nginx/html/content

EXPOSE 8080
