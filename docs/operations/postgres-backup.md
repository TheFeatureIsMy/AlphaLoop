# PostgreSQL Automated Offsite Backups (ECS / Cloud)

Production PostgreSQL data on Aliyun ECS resides in the Docker volume `pgdata`.
To eliminate single-host disk loss risk, schedule encrypted daily dumps to an
offsite S3-compatible bucket (recommended: **Cloudflare R2** — 10 GB free tier,
zero egress fees — or **Aliyun OSS** S3 endpoint).

## 1. Configure Backup Environment (`/opt/alphaloop/.env`)

Add the following variables to `/opt/alphaloop/.env` on the ECS host:

```env
# Optional dedicated passphrase (defaults to ALPHALOOP_ENCRYPTION_KEY if omitted)
# Store a copy in your password manager — losing it makes encrypted dumps unrecoverable.
BACKUP_ENCRYPTION_KEY=<strong-random-passphrase>
BACKUP_LOCAL_RETENTION_DAYS=7

# Option A: Cloudflare R2 / S3-compatible via AWS CLI
BACKUP_S3_URI=s3://alphaloop-backups/postgres
BACKUP_S3_ENDPOINT=https://<cloudflare-account-id>.r2.cloudflarestorage.com
AWS_ACCESS_KEY_ID=<r2-access-key-id>
AWS_SECRET_ACCESS_KEY=<r2-secret-access-key>
AWS_DEFAULT_REGION=auto

# Option B: rclone remote (alternative to AWS CLI)
# BACKUP_RCLONE_REMOTE=r2:alphaloop-backups/postgres
```

Set a **14-day or 30-day object lifecycle expiration rule** on the R2/OSS bucket
so offsite storage automatically prunes old dumps without extra delete permissions.

## 2. Smoke Test Manually

```bash
cd /opt/alphaloop
chmod +x scripts/backup-postgres.sh scripts/restore-postgres.sh

# Dry run (prints resolved paths without touching DB)
scripts/backup-postgres.sh --dry-run

# Run real encrypted dump + upload
scripts/backup-postgres.sh
```

## 3. Schedule Daily Cron (03:15 UTC)

```bash
crontab -e
```

Add:

```cron
15 3 * * * /opt/alphaloop/scripts/backup-postgres.sh >> /var/log/alphaloop-backup.log 2>&1
```

## 4. Verify & Restore Drill

Test decryption and checksum verification without modifying the database:

```bash
scripts/restore-postgres.sh /opt/alphaloop/backups/postgres/alphaloop-*.sql.gz.enc --verify-only
```

Full recovery onto a fresh or maintenance-stopped instance:

```bash
cd /opt/alphaloop
docker compose -f docker-compose.cloud.yml stop api worker
scripts/restore-postgres.sh /path/to/alphaloop-20261229T031500Z.sql.gz.enc --yes
docker compose -f docker-compose.cloud.yml run --rm migrate
docker compose -f docker-compose.cloud.yml up -d api worker
curl -sf http://127.0.0.1:8000/readiness
```
