# VPS'ga deploy

1. `git clone ... && cd qurulish-hisob`
2. `cp .env.example .env` va to'ldiring (`SECRET_KEY`, parol, bot token, domen)
3. `docker compose up -d --build`
4. nginx: `deploy/nginx.conf` ni `/etc/nginx/sites-available/` ga nusxalang, domenni almashtiring,
   `sudo certbot --nginx -d <domen>`, `sudo nginx -t && sudo systemctl reload nginx`
5. Admin: `docker compose exec web python manage.py createsuperuser`
6. Zaxira: `crontab -e` → `0 3 * * * /yo'l/deploy/backup.sh`

Yangilash: `git pull && docker compose up -d --build`
