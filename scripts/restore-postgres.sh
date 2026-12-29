#!/usr/bin/env bash
# Decrypt, verify checksum, and restore an encrypted AlphaLoop PostgreSQL backup.
#
# Usage:
#   scripts/restore-postgres.sh /path/to/alphaloop-db-YYYYMMDDTHHMMSSZ.sql.gz.enc --yes
#   scripts/restore-postgres.sh /path/to/backup.sql.gz.enc --verify-only
set -euo pipefail

BACKUP_FILE="${1:-}"
shift || true

VERIFY_ONLY=0
CONFIRMED=0
while [ $# -gt 0 ]; do
  case "$1" in
    --verify-only) VERIFY_ONLY=1; shift ;;
    --yes) CONFIRMED=1; shift ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [ -z "$BACKUP_FILE" ] || [ ! -f "$BACKUP_FILE" ]; then
  echo "Usage: scripts/restore-postgres.sh <backup.sql.gz.enc> [--verify-only | --yes]" >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DEPLOY_DIR="${DEPLOY_DIR:-$DEFAULT_ROOT}"
ENV_FILE="${ENV_FILE:-$DEPLOY_DIR/.env}"
COMPOSE_FILE="${COMPOSE_FILE:-$DEPLOY_DIR/docker-compose.cloud.yml}"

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
  echo "ERROR: set BACKUP_ENCRYPTION_KEY (or ALPHALOOP_ENCRYPTION_KEY) to decrypt backup" >&2
  exit 1
fi

SHA_FILE="${BACKUP_FILE}.sha256"
if [ -f "$SHA_FILE" ]; then
  echo "==> Verifying SHA-256 checksum..."
  if command -v sha256sum >/dev/null 2>&1; then
    (cd "$(dirname "$BACKUP_FILE")" && sha256sum -c "$(basename "$SHA_FILE")")
  else
    (cd "$(dirname "$BACKUP_FILE")" && shasum -a 256 -c "$(basename "$SHA_FILE")")
  fi
fi

echo "==> Verifying AES-256 decryption & gzip integrity..."
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:ENC_KEY -in "$BACKUP_FILE" | gzip -t
echo "==> Integrity check PASSED"

if [ "$VERIFY_ONLY" -eq 1 ]; then
  exit 0
fi

if [ "$CONFIRMED" -ne 1 ]; then
  echo "Refusing to restore into '${PG_DB}' without --yes flag." >&2
  echo "Tip: run with --verify-only first, or pass --yes after stopping api/worker." >&2
  exit 2
fi

echo "==> Restoring into PostgreSQL database '${PG_DB}' as '${PG_USER}'..."
if [ -f "$COMPOSE_FILE" ] && command -v docker >/dev/null 2>&1; then
  openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:ENC_KEY -in "$BACKUP_FILE" \
    | gunzip -c \
    | docker compose -f "$COMPOSE_FILE" exec -T postgres \
        psql -v ON_ERROR_STOP=1 -U "$PG_USER" -d "$PG_DB"
elif [ -n "${DATABASE_URL_ADMIN:-${DATABASE_URL:-}}" ] && command -v psql >/dev/null 2>&1; then
  openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:ENC_KEY -in "$BACKUP_FILE" \
    | gunzip -c \
    | psql -v ON_ERROR_STOP=1 "${DATABASE_URL_ADMIN:-$DATABASE_URL}"
else
  echo "ERROR: neither docker compose (${COMPOSE_FILE}) nor psql + DATABASE_URL is available" >&2
  exit 1
fi

echo "==> Restore completed. Remember to run 'alembic upgrade head' and verify /readiness."
