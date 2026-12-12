# Zaxiradan tiklash (restore)

Diqqat: tiklash joriy bazaning ustiga yozadi. Avval hozirgi holatning zaxirasini oling:
`./deploy/backup.sh`

1. Web va botni to'xtating (baza band bo'lmasligi uchun):
   `docker compose stop web bot`
2. Bazani tozalab qayta yarating:
   ```
   docker compose exec -T db psql -U qurilish_user -d postgres -c "DROP DATABASE qurilish_hisob;"
   docker compose exec -T db psql -U qurilish_user -d postgres -c "CREATE DATABASE qurilish_hisob OWNER qurilish_user;"
   ```
3. Zaxirani yuklang (fayl nomini o'zgartiring):
   `gunzip -c backups/db_YYYY-MM-DD_HHMMSS.sql.gz | docker compose exec -T db psql -U qurilish_user -d qurilish_hisob`
4. Ishga tushiring: `docker compose start web bot`
5. Tekshiring: saytga kirib ma'lumotlar bor-yo'qligini ko'ring.

Muhim: zaxiralar shu serverning o'zida turadi. Server yo'qolsa ular ham yo'qoladi.
Muntazam ravishda `backups/` ni boshqa joyga nusxalang (masalan: `scp` yoki `rclone`).
Restore'ni haqiqiy ma'lumot kiritishdan oldin sinab ko'ring.
