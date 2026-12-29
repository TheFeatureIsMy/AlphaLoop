#!/usr/bin/env bash
# Encrypted PostgreSQL backup for AlphaLoop production (ECS / Docker Compose).
#
# Creates a gzip-compressed, AES-256-CBC (PBKDF2) encrypted SQL dump + SHA-256
# checksum, optionally uploads to any S3-compatible object store (Cloudflare R2,
# Aliyun OSS S3 endpoint, AWS S3, GCS Interop) via `aws` CLI or `rclone`, and
# prunes expired local snapshots.
#
# Usage:
#   scripts/backup-postgres.sh [--local-only] [--dry-run]
#
# Environment (loaded from /opt/alphaloop/.env or $ENV_FILE if present):
#   DEPLOY_DIR                   default /opt/alphaloop (or repo root locally)
#   COMPOSE_FILE                 default $DEPLOY_DIR/docker-compose.cloud.yml
#   POSTGRES_USER / POSTGRES_DB  from .env (fallback: alphaloop)
#   BACKUP_DIR                   default $DEPLOY_DIR/backups/postgres
#   BACKUP_ENCRYPTION_KEY        required (falls back to ALPHALOOP_ENCRYPTION_KEY / PULSEDESK_ENCRYPTION_KEY)
#   BACKUP_LOCAL_RETENTION_DAYS  default 7
#   BACKUP_S3_URI                e.g. s3://alphaloop-backups/postgres  (optional)
#   BACKUP_S3_ENDPOINT           e.g. https://<account>.r2.cloudflarestorage.com (optional)
#   BACKUP_RCLONE_REMOTE         e.g. r2:alphaloop-backups/postgres (alternative to aws cli)
set -euo pipefail
umask 077

LOCAL_ONLY=0
DRY_RUN=0
while [ $# -gt 0 ]; do
  case "$1" in
    --local-only) LOCAL_ONLY=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) sed -n '2,24p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DEPLOY_DIR="${DEPLOY_DIR:-$DEFAULT_ROOT}"
ENV_FILE="${ENV_FILE:-$DEPLOY_DIR/.env}"
COMPOSE_FILE="${COMPOSE_FILE:-$DEPLOY_DIR/docker-compose.cloud.yml}"
BACKUP_DIR="${BACKUP_DIR:-$DEPLOY_DIR/backups/postgres}"
RETENTION_DAYS="${BACKUP_LOCAL_RETENTION_DAYS:-7}"

if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

PG_USER="${POSTGRES_USER:-alphaloop}"
PG_DB="${POSTGRES_DB:-alphaloop}"
export ENC_KEY="${BACKUP_ENCRYPTION_KEY:-${ALPHALOOP_ENCRYPTION_KEY:-${PULSEDESK_ENCRYPTION_KEY:-}}}"

if [ -z "$ENC_KEY" ]; then
  echo "ERROR: set BACKUP_ENCRYPTION_KEY (or ALPHALOOP_ENCRYPTION_KEY) before running backups" >&2
  exit 1
fi

command -v openssl >/dev/null 2>&1 || { echo "ERROR: openssl is required" >&2; exit 1; }
command -v gzip >/dev/null 2>&1 || { echo "ERROR: gzip is required" >&2; exit 1; }

TS="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/alphaloop-${PG_DB}-${TS}.sql.gz.enc"
SHA_FILE="${OUT_FILE}.sha256"

if [ "$DRY_RUN" -eq 1 ]; then
  echo "[dry-run] deploy_dir=${DEPLOY_DIR}"
  echo "[dry-run] compose_file=${COMPOSE_FILE}"
  echo "[dry-run] postgres=${PG_USER}@${PG_DB}"
  echo "[dry-run] output=${OUT_FILE}"
  echo "[dry-run] local_only=${LOCAL_ONLY} s3_uri=${BACKUP_S3_URI:-none} rclone=${BACKUP_RCLONE_REMOTE:-none}"
  exit 0
fi

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

TMP_FILE="${OUT_FILE}.tmp"
trap 'rm -f "$TMP_FILE"' EXIT

echo "==> Dumping and encrypting PostgreSQL database '${PG_DB}'..."
if [ -f "$COMPOSE_FILE" ] && command -v docker >/dev/null 2>&1; then
  docker compose -f "$COMPOSE_FILE" exec -T postgres \
    pg_dump -U "$PG_USER" -d "$PG_DB" --no-owner --no-privileges --format=plain \
    | gzip -9 \
    | openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:ENC_KEY -out "$TMP_FILE"
elif [ -n "${DATABASE_URL_ADMIN:-${DATABASE_URL:-}}" ] && command -v pg_dump >/dev/null 2>&1; then
  pg_dump "${DATABASE_URL_ADMIN:-$DATABASE_URL}" --no-owner --no-privileges --format=plain \
    | gzip -9 \
    | openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:ENC_KEY -out "$TMP_FILE"
else
  echo "ERROR: neither docker compose (${COMPOSE_FILE}) nor pg_dump + DATABASE_URL is available" >&2
  exit 1
fi

if [ ! -s "$TMP_FILE" ]; then
  echo "ERROR: backup file is empty; aborting" >&2
  exit 1
fi

# Verify decryption + gzip stream integrity before committing final artifact
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:ENC_KEY -in "$TMP_FILE" | gzip -t
mv "$TMP_FILE" "$OUT_FILE"
chmod 600 "$OUT_FILE"

if command -v sha256sum >/dev/null 2>&1; then
  (cd "$BACKUP_DIR" && sha256sum "$(basename "$OUT_FILE")" > "$(basename "$SHA_FILE")")
else
  (cd "$BACKUP_DIR" && shasum -a 256 "$(basename "$OUT_FILE")" > "$(basename "$SHA_FILE")")
fi
chmod 600 "$SHA_FILE"

SIZE_BYTES="$(wc -c < "$OUT_FILE" | tr -d ' ')"
echo "==> Verified local backup: ${OUT_FILE} (${SIZE_BYTES} bytes)"

if [ "$LOCAL_ONLY" -eq 0 ]; then
  if [ -n "${BACKUP_S3_URI:-}" ]; then
    command -v aws >/dev/null 2>&1 || { echo "ERROR: aws CLI required when BACKUP_S3_URI is set" >&2; exit 1; }
    AWS_ARGS=()
    if [ -n "${BACKUP_S3_ENDPOINT:-}" ]; then
      AWS_ARGS+=(--endpoint-url "$BACKUP_S3_ENDPOINT")
    fi
    DEST="${BACKUP_S3_URI%/}/$(basename "$OUT_FILE")"
    DEST_SHA="${BACKUP_S3_URI%/}/$(basename "$SHA_FILE")"
    echo "==> Uploading backup to ${DEST}..."
    aws "${AWS_ARGS[@]}" s3 cp "$OUT_FILE" "$DEST" --only-show-errors
    aws "${AWS_ARGS[@]}" s3 cp "$SHA_FILE" "$DEST_SHA" --only-show-errors
    echo "==> Offsite S3/R2 upload complete"
  elif [ -n "${BACKUP_RCLONE_REMOTE:-}" ]; then
    command -v rclone >/dev/null 2>&1 || { echo "ERROR: rclone required when BACKUP_RCLONE_REMOTE is set" >&2; exit 1; }
    echo "==> Uploading backup via rclone to ${BACKUP_RCLONE_REMOTE}..."
    rclone copy "$OUT_FILE" "$BACKUP_RCLONE_REMOTE"
    rclone copy "$SHA_FILE" "$BACKUP_RCLONE_REMOTE"
    echo "==> Offsite rclone upload complete"
  else
    echo "==> Note: BACKUP_S3_URI and BACKUP_RCLONE_REMOTE are unset; kept local backup only."
  fi
fi

# Prune old local encrypted backups beyond retention window
find "$BACKUP_DIR" -maxdepth 1 -type f \( -name 'alphaloop-*.sql.gz.enc' -o -name 'alphaloop-*.sql.gz.enc.sha256' \) \
  -mtime "+${RETENTION_DAYS}" -delete 2>/dev/null || true

echo "==> Backup completed successfully."
