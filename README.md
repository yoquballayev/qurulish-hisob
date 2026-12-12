python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # Linux / macOS
pip install -r requirements.txt
```

`.env` faylida `SECURE_SSL_REDIRECT=False` bo'lishi kerak, aks holda testlar 301 redirect
sababli yiqiladi. Keyin:

```bash
python manage.py test
```

## Loyiha tuzilmasi

```
config/            Django sozlamalari (settings.py, urls.py, wsgi.py)
moliya/            Asosiy ilova: modellar, viewlar, shablonlar, testlar
  models.py        Obyekt, ObyektAzosi, Xarajat, Avans, Kategoriya, TaklifHavolasi,
                   TelegramOTP, AmalLogi
  views.py         Sahifalar, ruxsat tekshiruvi, OTP tasdiqlash, Excel eksport
  templates/       HTML shablonlar
  tests.py         Veb qism testlari
  test_bot.py      Telegram bot testlari
bot.py             Telegram bot (OTP kodlarini yuboradi)
deploy/            nginx konfiguratsiyasi, backup skripti, restore yo'riqnomasi
compose.yaml       Docker xizmatlari: db, redis, migrate, web, bot
Dockerfile         Ilova image'i (root bo'lmagan `app` foydalanuvchisi bilan)
.env.example       Sozlamalar namunasi (lokal va production)
```

## Docker xizmatlari

| Xizmat | Vazifasi |
|---|---|
| `db` | PostgreSQL 19 |
| `redis` | Kesh va OTP urinishlari limiti |
| `migrate` | Migratsiya va static fayllarni yig'ish. Bir marta ishlab `Exited (0)` bo'ladi, bu normal |
| `web` | gunicorn, faqat `127.0.0.1:8001` da ochiq |
| `bot` | Telegram bot |

## Serverga deploy

VPS'ga o'rnatish bosqichlari [DEPLOY.md](DEPLOY.md) da yozilgan. Qisqacha:

1. `.env` ni **PRODUCTION** qiymatlari bilan to'ldirish (domen va `https://`).
2. `docker compose up -d --build`.
3. nginx: [deploy/nginx.conf](deploy/nginx.conf) va certbot orqali HTTPS.

HTTPS majburiy: production'da cookie'lar faqat HTTPS orqali ishlaydi.

## Zaxira (backup) va tiklash

- Kunlik zaxira: [deploy/backup.sh](deploy/backup.sh) (cron orqali). 14 kundan eski
  zaxiralar o'chiriladi.
- Tiklash: [deploy/RESTORE.md](deploy/RESTORE.md).
- Zaxiralar `backups/` papkasiga yoziladi va git'ga tushmaydi.
  Ularni muntazam boshqa joyga ham nusxalang.

## Xavfsizlik eslatmalari

- `.env` faylini hech qachon git'ga qo'shmang va hech kimga yubormang.
- Bot tokeni oshkor bo'lsa, @BotFather orqali darhol yangilang.
- `web` porti faqat `127.0.0.1` da ochiq. Uni `0.0.0.0` ga ochmang: OTP limitlari
  nginx yuborgan `X-Real-IP` ga tayanadi.
