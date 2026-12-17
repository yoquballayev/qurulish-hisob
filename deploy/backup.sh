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

# Nusxani yopiq Telegram kanalga yuborish (.env da ZAXIRA_KANAL_ID bo'lsa).
# Server yo'qolsa ham zaxira Telegramda qoladi. Yuborilmasa, zaxira baribir serverda turadi.
env_qiymat() {
  [ -f .env ] || return 0
  { grep -E "^$1=" .env || true; } | tail -n 1 | cut -d= -f2- | tr -d '\r' | sed -e 's/^["'"'"']//' -e 's/["'"'"']$//'
}
KANAL="$(env_qiymat ZAXIRA_KANAL_ID)"
TOKEN="$(env_qiymat TELEGRAM_BOT_TOKEN)"
if [ -n "$KANAL" ] && [ -n "$TOKEN" ]; then
  HAJM=$(stat -c %s "$FINAL")
  if [ "$HAJM" -gt 49000000 ]; then
    echo "OGOHLANTIRISH: zaxira 49 MB dan katta, Telegramga yuborilmadi." >&2
  # Token buyruq qatorida ko'rinmasligi uchun manzil curl'ga stdin orqali beriladi
  elif printf 'url = "https://api.telegram.org/bot%s/sendDocument"\n' "$TOKEN" | curl -sS --fail -o /dev/null --max-time 120 -K - \
      -F chat_id="$KANAL" \
      -F disable_notification=true \
      -F caption="📦 Zaxira $(date '+%d.%m.%Y %H:%M') · $(du -h "$FINAL" | cut -f1)" \
      -F document=@"$FINAL"; then
    echo "OK: Telegram kanalga yuborildi"
  else
    echo "OGOHLANTIRISH: Telegram kanalga yuborilmadi (zaxira serverda saqlandi)." >&2
  fi
fi
