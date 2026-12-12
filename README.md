# Qurilish Hisob — BOBUR'S PROJECT

Qurilish obyektlari bo'yicha xarajat va avanslarni hisobga olish uchun veb-ilova.
Prorab, ustalar va buyurtmachilar bitta obyektda birga ishlaydi. Har bir a'zo faqat
o'ziga ruxsat berilgan narsani ko'radi va o'zgartiradi.

## Imkoniyatlar

- **Obyektlar:** obyekt yaratish, faol yoki tugallangan deb belgilash, o'chirish.
- **Xarajatlar:** mahsulot yoki xizmat, miqdor, birlik (dona, kg, qop, metr, m² …), narx va
  kategoriya. Jami summa avtomatik hisoblanadi.
- **Avanslar:** so'm yoki dollarda, kurs bilan. Qoldiq avtomatik hisoblanadi.
- **A'zolar va rollar:** Egasi (Prorab), Usta / Ishchi, Klient (Buyurtmachi).
  Har bir a'zoga alohida ruxsat beriladi: ko'rish, qo'shish, tahrirlash, Excel yuklash.
- **Taklif havolasi:** obyektga yangi a'zoni havola orqali qo'shish (muddati cheklangan,
  bir martalik).
- **Excel eksport:** bitta obyekt yoki barcha obyektlar bo'yicha.
- **Amallar logi:** kim, qachon, nimani o'zgartirgani yozib boriladi.
- **Telegram orqali ro'yxatdan o'tish:** foydalanuvchi botga telefon raqamini yuboradi
  va 6 xonali tasdiqlash kodini oladi. Kod 5 daqiqa amal qiladi. So'rovlar soni va
  noto'g'ri urinishlar cheklangan.

## Texnologiyalar

| Qism | Texnologiya |
|---|---|
| Backend | Django 6.1, django-unfold (admin panel) |
| Ma'lumotlar bazasi | PostgreSQL 19 (lokal sinov uchun SQLite ham ishlaydi) |
| Kesh / OTP limitlari | Redis 7 |
| Telegram bot | aiogram 3 (polling) |
| Server | gunicorn + whitenoise, nginx orqasida |
| Ishga tushirish | Docker Compose |

## Lokal ishga tushirish (Docker bilan)

Kerak: Docker Desktop va Git.

1. Repozitoriyani yuklab oling:
   ```bash
   git clone https://github.com/yoquballayev/qurulish-hisob.git
   cd qurulish-hisob
   ```
2. `.env` faylini yarating va to'ldiring:
   ```bash
   cp .env.example .env
   ```
   Lokal uchun `.env.example` dagi **LOKAL** bo'limi qiymatlarini qoldiring. Quyidagilarni
   o'zingiz yozing:
   - `SECRET_KEY`: `python -c "import secrets; print(secrets.token_urlsafe(64))"`
   - `DOCKER_POSTGRES_PASSWORD`: istalgan kuchli parol
   - `TELEGRAM_BOT_TOKEN`: @BotFather'dan olingan token
3. Ishga tushiring:
   ```bash
   docker compose up -d --build
   ```
4. Admin foydalanuvchi yarating:
   ```bash
   docker compose exec web python manage.py createsuperuser
   ```
5. Brauzerda oching: http://localhost:8001
   Admin panel: http://localhost:8001/admin/

Holatni tekshirish va loglar:

```bash
docker compose ps
docker compose logs --tail=50 web bot
```

To'xtatish (ma'lumotlar saqlanib qoladi):

```bash
docker compose down
```

> ⚠️ `docker compose down -v` ishlatmang: u bazadagi barcha ma'lumotlarni o'chirib yuboradi.

## Testlar

Docker ichida:

```bash
docker compose exec web python manage.py test
```

Docker'siz (virtual muhitda, SQLite bilan):

```bash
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

## Dizayn

- Yorug‘ va qorong‘i tema (Sozlamalar → Ko‘rinish yoki yuqoridagi oy/quyosh tugmasi).
  Tanlov brauzerda saqlanadi, standart holatda qurilma sozlamasiga moslashadi.
- Telefon: pastki menyu va pastdan chiqadigan oynalar. Planshet: ikonkali yon menyu.
  Kompyuter: to‘liq yon menyu va jadvallar.
- Ikonkalar: [Lucide](https://lucide.dev) (`moliya/templatetags/ui.py`, `{% icon "nomi" %}`).
- Shrift: Inter (serverning o‘zidan yuklanadi, tashqi CDN yo‘q).

### Dizayn (CSS) ni qayta yig‘ish

Tayyor CSS `moliya/static/moliya/css/app.css` repoda turadi, shuning uchun oddiy ishga
tushirish uchun hech narsa qilish shart emas. Shablonlarda yangi Tailwind klasslari
ishlatsangiz yoki `assets/tailwind.css` ni o‘zgartirsangiz, CSS'ni qayta yig‘ing:

1. Tailwind standalone CLI'ni yuklab oling (Node.js shart emas):
   https://github.com/tailwindlabs/tailwindcss/releases/latest
   (Windows: `tailwindcss-windows-x64.exe`, Linux: `tailwindcss-linux-x64`).
2. Loyiha papkasida ishga tushiring:
   ```bash
   tailwindcss -i assets/tailwind.css -o moliya/static/moliya/css/app.css --minify
   ```

## Loyiha tuzilmasi

```
config/            Django sozlamalari (settings.py, urls.py, wsgi.py)
moliya/            Asosiy ilova: modellar, viewlar, shablonlar, testlar
  models.py        Obyekt, ObyektAzosi, Xarajat, Avans, Kategoriya, TaklifHavolasi,
                   TelegramOTP, AmalLogi
  views.py         Sahifalar, ruxsat tekshiruvi, OTP tasdiqlash, Excel eksport
  templates/       HTML shablonlar (_base, _app, _auth — umumiy qolip)
  templatetags/    {% icon %} — Lucide ikonkalari
  static/moliya/   CSS, JS, shrift, logotip
  tests.py         Veb qism testlari
  test_bot.py      Telegram bot testlari
bot.py             Telegram bot (OTP kodlarini yuboradi)
assets/            Tailwind manba CSS (ranglar, tema, komponentlar)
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
