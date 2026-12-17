# Zaxiradan tiklash (restore)

Diqqat: tiklash joriy bazaning ustiga yozadi. Avval hozirgi holatning zaxirasini oling:
`./deploy/backup.sh`

1. Zaxira fayli butunligini tekshiring (xato bersa, TO'XTANG va boshqa faylni tanlang):
   `gzip -t backups/db_YYYY-MM-DD_HHMMSS.sql.gz && echo OK`
2. Web va botni to'xtating (baza band bo'lmasligi uchun):
   `docker compose stop web bot`
3. Bazani tozalab qayta yarating:
   ```
   docker compose exec -T db psql -U qurilish_user -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE qurilish_hisob;"
   docker compose exec -T db psql -U qurilish_user -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE qurilish_hisob OWNER qurilish_user;"
   ```
4. Zaxirani yuklang (fayl nomini o'zgartiring). `pipefail` gunzip xatosini,
   `ON_ERROR_STOP` esa SQL xatosini yashirmaydi:
   ```
   bash -c 'set -o pipefail; gunzip -c backups/db_YYYY-MM-DD_HHMMSS.sql.gz | docker compose exec -T db psql -U qurilish_user -d qurilish_hisob -v ON_ERROR_STOP=1 -q' && echo "RESTORE OK"
   ```
   "RESTORE OK" chiqmasa, web/botni ishga tushirmang va xatoni o'rganing.
5. Ishga tushiring: `docker compose start web bot`
6. Tekshiring: saytga kirib ma'lumotlar bor-yo'qligini ko'ring.

Muhim: zaxiralar shu serverning o'zida ham turadi. `.env` da `ZAXIRA_KANAL_ID` bo'lsa,
har bir zaxira yopiq Telegram kanalga ham yuboriladi. Server yo'qolsa, kanaldan oxirgi
`.sql.gz` faylni yuklab oling va serverga ko'chiring, keyin yuqoridagi qadamlar bilan tiklang:
`scp db_YYYY-MM-DD_HHMMSS.sql.gz root@SERVER_IP:/srv/qurulish-hisob/backups/`
Restore'ni haqiqiy ma'lumot kiritishdan oldin sinab ko'ring.
