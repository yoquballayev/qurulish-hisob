#!/usr/bin/env bash
# Kunlik zaxira. Cron:  0 3 * * * /srv/qurilish-hisob/deploy/backup.sh
# Xavfsiz tartib: avval vaqtinchalik faylga yoziladi, muvaffaqiyatli bo'lsagina
# asosiy nomga ko'chiriladi. Xatoda eski zaxiralarga tegilmaydi.
set -euo pipefail
cd "$(dirname "$0")/.."

BACKUP_DIR="backups"
KEEP_DAYS=14
mkdir -p "$BACKUP_DIR"
FINAL="$BACKUP_DIR/db_$(date +%F_%H%M%S).sql.gz"
TMP="$(mktemp "$BACKUP_DIR/.tmp_backup.XXXXXX")"

cleanup_on_error() {
  rm -f "$TMP"
  echo "XATO: zaxira yaratilmadi, eski zaxiralar saqlandi." >&2
}
trap cleanup_on_error ERR

docker compose exec -T db pg_dump -U qurilish_user -d qurilish_hisob | gzip > "$TMP"

# Tekshiruv: fayl bo'sh emas va gzip butun
[ -s "$TMP" ]
gzip -t "$TMP"

mv "$TMP" "$FINAL"
trap - ERR
echo "OK: $FINAL"

# Eski zaxiralarni faqat yangisi muvaffaqiyatli yaratilgandan keyin tozalash
find "$BACKUP_DIR" -name 'db_*.sql.gz' -mtime +"$KEEP_DAYS" -delete
