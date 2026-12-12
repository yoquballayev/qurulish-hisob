#!/usr/bin/env bash
# Kunlik zaxira. Cron:  0 3 * * * /srv/qurilish-hisob/deploy/backup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
docker compose exec -T db pg_dump -U qurilish_user -d qurilish_hisob | gzip > "backups/db_$(date +%F).sql.gz"
find backups -name 'db_*.sql.gz' -mtime +14 -delete
