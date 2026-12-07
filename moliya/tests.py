from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.core.cache import cache
from .views import otp_tekshir_va_tasdiqla, otp_cache_key

from django.core.cache import cache

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
import openpyxl

from .models import (
    AmalLogi,
    Avans,
    Kategoriya,
    Obyekt,
    ObyektAzosi,
    TaklifHavolasi,
    TelegramOTP,
    Xarajat,
)

User = get_user_model()


class QurilishHisobFullTest(TestCase):
    def setUp(self):
        cache.clear()

        self.ega = User.objects.create_user(
            username="998901112233",
            password="password123",
            first_name="Prorab",
        )
        self.usta = User.objects.create_user(
            username="998904445566",
            password="password123",
            first_name="Usta Ali",
        )
        self.klient = User.objects.create_user(
            username="998907778899",
            password="password123",
            first_name="Klient Vali",
        )
        self.begona = User.objects.create_user(
            username="998900001122",
            password="password123",
            first_name="Begona",
        )

        self.kategoriya = Kategoriya.objects.create(ega=self.ega, nomi="Qurilish mollari")
        self.obyekt = Obyekt.objects.create(nomi="Chilonzor 9-kvartal", ega=self.ega)
        ObyektAzosi.objects.create(
            obyekt=self.obyekt,
            foydalanuvchi=self.ega,
            rol="egasi",
            **ObyektAzosi.standart_ruxsatlar("egasi"),
        )
        ObyektAzosi.objects.create(
            obyekt=self.obyekt,
            foydalanuvchi=self.usta,
            rol="usta",
            **ObyektAzosi.standart_ruxsatlar("usta"),
        )
        ObyektAzosi.objects.create(
            obyekt=self.obyekt,
            foydalanuvchi=self.klient,
            rol="klient",
            **ObyektAzosi.standart_ruxsatlar("klient"),
        )

    def test_01_auth_va_otp_royxatdan_otish(self):
        # Muddati o'tgan OTP rad etilishi kerak
        eski_otp = TelegramOTP.objects.create(
            telefon="998905556677",
            telegram_id=123456789,
            kod="111111",
            ishlatilgan=False,
        )
        TelegramOTP.objects.filter(pk=eski_otp.pk).update(
            yaratilgan_sana=timezone.now() - timedelta(minutes=10)
        )

        res_eski = self.client.post(
            reverse("royxatdan_otish"),
            {
                "ism": "Yangi User",
                "telefon": "+998 90 555 66 77",
                "otp_kod": "111111",
                "parol": "secret123",
                "parol2": "secret123",
            },
        )
        self.assertEqual(res_eski.status_code, 200)
        self.assertFalse(User.objects.filter(username="998905556677").exists())

        # Yaroqli OTP bilan ro'yxatdan o'tish
        TelegramOTP.objects.create(
            telefon="998905556677",
            telegram_id=123456789,
            kod="654321",
            ishlatilgan=False,
        )
        res_ok = self.client.post(
            reverse("royxatdan_otish"),
            {
                "ism": "Yangi User",
                "telefon": "+998 90 555 66 77",
                "otp_kod": "654321",
                "parol": "secret123",
                "parol2": "secret123",
            },
        )
        self.assertRedirects(res_ok, reverse("dashboard"))
        self.assertTrue(User.objects.filter(username="998905556677").exists())

        # Qayta o'sha OTP ishlatilmasligi kerak
        self.client.logout()
        res_login = self.client.post(
            reverse("kirish"),
            {"telefon": "998905556677", "parol": "secret123"},
        )
        self.assertRedirects(res_login, reverse("dashboard"))

    def test_02_dashboard_va_begona_foydalanuvchi_ruxsati(self):
        self.client.force_login(self.begona)
        res_dash = self.client.get(reverse("dashboard"))
        self.assertEqual(res_dash.status_code, 200)
        self.assertEqual(len(res_dash.context["obyekt_royxat"]), 0)

        res_detail = self.client.get(reverse("obyekt_detail", args=[self.obyekt.id]))
        self.assertEqual(res_detail.status_code, 403)

    def test_03_avans_xarajat_crud_va_audit_log(self):
        self.client.force_login(self.ega)

        # Avans qo'shish (USD + UZS)
        self.client.post(
            reverse("avans_qoshish"),
            {
                "obyekt": self.obyekt.id,
                "sana": timezone.localdate().isoformat(),
                "summa": "100",
                "valyuta": "USD",
                "kurs": "12800",
                "izoh": "Boshlang'ich avans",
            },
        )
        avans = Avans.objects.get(obyekt=self.obyekt)
        self.assertEqual(avans.summa_uzs, Decimal("1280000.00"))

        # Xarajat qo'shish (2 ta qator)
        self.client.post(
            reverse("xarajat_qoshish"),
            {
                "obyekt": self.obyekt.id,
                "sana": timezone.localdate().isoformat(),
                "mahsulot_nomi[]": ["Sement M400", "Armatura 12mm"],
                "kategoriya[]": [str(self.kategoriya.id), ""],
                "miqdor[]": ["10", "5"],
                "birlik[]": ["qop", "metr"],
                "dona_narxi[]": ["50000", "30000"],
            },
        )
        self.obyekt.refresh_from_db()
        self.assertEqual(self.obyekt.jami_avans, Decimal("1280000.00"))
        self.assertEqual(self.obyekt.jami_xarajat, Decimal("650000.00"))
        self.assertEqual(self.obyekt.qoldiq, Decimal("630000.00"))

        xarajat = Xarajat.objects.get(mahsulot_nomi="Sement M400")

        # Xarajatni tahrirlash
        self.client.post(
            reverse("xarajat_tahrirlash", args=[xarajat.id]),
            {
                "sana": timezone.localdate().isoformat(),
                "mahsulot_nomi": "Sement M500",
                "kategoriya": str(self.kategoriya.id),
                "miqdor": "10",
                "birlik": "qop",
                "dona_narxi": "55000",
                "izoh": "Yangilandi",
            },
        )
        xarajat.refresh_from_db()
        self.assertEqual(xarajat.jami_uzs, Decimal("550000.00"))

        # Avansni tahrirlash
        self.client.post(
            reverse("avans_tahrirlash", args=[avans.id]),
            {
                "sana": timezone.localdate().isoformat(),
                "summa": "1500000",
                "valyuta": "UZS",
                "kurs": "1",
                "izoh": "So'mda yangilandi",
            },
        )
        avans.refresh_from_db()
        self.assertEqual(avans.summa_uzs, Decimal("1500000.00"))

        # Loglar yozilganini tekshirish
        log_turlari = list(
            AmalLogi.objects.filter(obyekt=self.obyekt).values_list("amal_turi", flat=True)
        )
        self.assertIn("Avans qo‘shildi", log_turlari)
        self.assertIn("Xarajat qo‘shildi", log_turlari)
        self.assertIn("Xarajat o‘zgartirildi", log_turlari)
        self.assertIn("Avans o‘zgartirildi", log_turlari)

        # O'chirish va logga yozilishi
        self.client.post(reverse("xarajat_ochirish", args=[xarajat.id]))
        self.assertFalse(Xarajat.objects.filter(pk=xarajat.pk).exists())
        self.assertTrue(
            AmalLogi.objects.filter(obyekt=self.obyekt, amal_turi="Xarajat o‘chirildi").exists()
        )

    def test_04_rol_ruxsatlari_usta_va_klient(self):
        # Usta avans qo'sha olmaydi (403), lekin xarajat qo'sha oladi
        self.client.force_login(self.usta)
        res_avans_403 = self.client.post(
            reverse("avans_qoshish"),
            {"obyekt": self.obyekt.id, "summa": "100000", "valyuta": "UZS"},
        )
        self.assertEqual(res_avans_403.status_code, 403)

        res_xarajat_ok = self.client.post(
            reverse("xarajat_qoshish"),
            {
                "obyekt": self.obyekt.id,
                "sana": timezone.localdate().isoformat(),
                "mahsulot_nomi[]": ["Qum"],
                "kategoriya[]": [""],
                "miqdor[]": ["2"],
                "birlik[]": ["m3"],
                "dona_narxi[]": ["90000"],
            },
        )
        self.assertEqual(res_xarajat_ok.status_code, 302)
        self.assertTrue(Xarajat.objects.filter(obyekt=self.obyekt, mahsulot_nomi="Qum").exists())

        # Klient xarajat qo'sha olmaydi (403)
        self.client.force_login(self.klient)
        res_klient_403 = self.client.post(
            reverse("xarajat_qoshish"),
            {
                "obyekt": self.obyekt.id,
                "sana": timezone.localdate().isoformat(),
                "mahsulot_nomi[]": ["G'isht"],
                "kategoriya[]": [""],
                "miqdor[]": ["100"],
                "birlik[]": ["dona"],
                "dona_narxi[]": ["2000"],
            },
        )
        self.assertEqual(res_klient_403.status_code, 403)

    def test_05_taklif_havolasi_bir_martalik(self):
        self.client.force_login(self.ega)

        self.client.post(
            reverse("taklif_yaratish", args=[self.obyekt.id]),
            {"rol": "usta"},
        )

        taklif = TaklifHavolasi.objects.filter(
            obyekt=self.obyekt
        ).first()

        self.assertIsNotNone(taklif)
        self.assertTrue(taklif.yaroqlimi)

        self.client.force_login(self.begona)

        url = reverse("taklif_qabul_qilish", args=[taklif.token])

        # 1. GET orqali faqat tasdiqlash sahifasi ochilishi kerak
        res_get = self.client.get(url)

        self.assertEqual(res_get.status_code, 200)

        self.assertFalse(
            ObyektAzosi.objects.filter(
                obyekt=self.obyekt,
                foydalanuvchi=self.begona,
            ).exists()
        )

        taklif.refresh_from_db()
        self.assertFalse(taklif.ishlatilgan)

        # 2. POST orqali taklif qabul qilinadi
        res_post = self.client.post(url)

        self.assertRedirects(
            res_post,
            reverse("obyekt_detail", args=[self.obyekt.id]),
        )

        self.assertTrue(
            ObyektAzosi.objects.filter(
                obyekt=self.obyekt,
                foydalanuvchi=self.begona,
                rol="usta",
            ).exists()
        )

        taklif.refresh_from_db()
        self.assertTrue(taklif.ishlatilgan)
        self.assertFalse(taklif.yaroqlimi)

        # 3. Qayta ishlatishga ruxsat berilmasligi kerak
        res_again = self.client.post(url)

        self.assertRedirects(res_again, reverse("dashboard"))

    def test_06_excel_export_va_obyekt_ochirish(self):
        Avans.objects.create(
            obyekt=self.obyekt,
            summa=Decimal("500000"),
            valyuta="UZS",
            kiritgan_xodim=self.ega,
        )
        Xarajat.objects.create(
            obyekt=self.obyekt,
            mahsulot_nomi="Kabel",
            miqdor=Decimal("20"),
            birlik="metr",
            dona_narxi=Decimal("10000"),
            kiritgan_xodim=self.ega,
        )

        self.client.force_login(self.ega)
        res_excel = self.client.get(reverse("excel_export_obyekt", args=[self.obyekt.id]))
        self.assertEqual(res_excel.status_code, 200)
        self.assertIn(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            res_excel["Content-Type"],
        )

        wb = openpyxl.load_workbook(BytesIO(res_excel.content))
        ws = wb.active
        barcha_matnlar = [
            str(cell.value)
            for row in ws.iter_rows()
            for cell in row
            if cell.value is not None
        ]
        self.assertIn("Kabel", barcha_matnlar)

        # Obyektni o'chirish
        obyekt_id = self.obyekt.id
        res_del = self.client.post(reverse("obyekt_ochirish", args=[obyekt_id]))
        self.assertRedirects(res_del, reverse("dashboard"))
        self.assertFalse(Obyekt.objects.filter(pk=obyekt_id).exists())

    def test_07_otp_besh_xato_urinishdan_keyin_bloklanadi(self):
        telefon = "998901234567"
        ip = "127.0.0.1"

        # Birinchi 4 ta urinish noto'g'ri
        for _ in range(4):
            natija = otp_tekshir_va_tasdiqla(
                telefon,
                "000000",
                ip
            )
            self.assertEqual(natija["status"], "invalid")

        # 5-urinishda bloklanishi kerak
        natija = otp_tekshir_va_tasdiqla(
            telefon,
            "000000",
            ip
        )

        self.assertEqual(natija["status"], "blocked")
        self.assertEqual(natija["wait"], 600)

        # Blokdan keyin ham kod tekshirilmasligi kerak
        natija = otp_tekshir_va_tasdiqla(
            telefon,
            "000000",
            ip
        )

        self.assertEqual(natija["status"], "blocked")

    def test_08_otp_faqat_bir_marta_ishlatiladi(self):
        telefon = "998902223344"
        ip = "127.0.0.1"

        otp = TelegramOTP.objects.create(
            telefon=telefon,
            telegram_id=123456789,
            kod="654321",
            ishlatilgan=False,
        )

        # Birinchi tekshiruv muvaffaqiyatli
        natija = otp_tekshir_va_tasdiqla(
            telefon,
            "654321",
            ip
        )

        self.assertEqual(natija["status"], "ok")

        otp.refresh_from_db()
        self.assertTrue(otp.ishlatilgan)

        # Ikkinchi marta ishlatish mumkin emas
        natija = otp_tekshir_va_tasdiqla(
            telefon,
            "654321",
            ip
        )

        self.assertEqual(natija["status"], "invalid")

    def test_09_otp_ip_limit_20_urinish(self):
        ip = "192.0.2.10"

        # Bir IP orqali 19 ta xato urinish
        for i in range(19):
            telefon = f"99890{i:07d}"

            natija = otp_tekshir_va_tasdiqla(
                telefon, "000000", ip
            )

            self.assertEqual(natija["status"], "invalid")

        # 20-urinishda IP bloklanishi kerak
        natija = otp_tekshir_va_tasdiqla(
            "998909999999", "000000", ip
        )

        self.assertEqual(natija["status"], "blocked")
        self.assertEqual(natija["wait"], 600)

    def test_10_togri_otp_xato_hisoblagichini_tozalaydi(self):
        telefon = "998901234567"
        ip = "127.0.0.1"

        # Bitta noto'g'ri urinish
        natija = otp_tekshir_va_tasdiqla(
            telefon, "000000", ip
        )

        self.assertEqual(natija["status"], "invalid")

        # Telefon + IP hisoblagichini aniqlash
        phone_key = otp_cache_key(
            "fail:phone",
            f"{telefon}:{ip}"
        )

        self.assertEqual(cache.get(phone_key), 1)

        # To'g'ri OTP yaratish
        TelegramOTP.objects.create(
            telefon=telefon,
            telegram_id=123456789,
            kod="654321",
            ishlatilgan=False,
        )

        # To'g'ri OTP bilan tekshirish
        natija = otp_tekshir_va_tasdiqla(
            telefon, "654321", ip
        )

        self.assertEqual(natija["status"], "ok")

        # Telefon + IP xato hisoblagichi tozalanganini tekshirish
        self.assertIsNone(cache.get(phone_key))

    def test_11_tashqi_refererga_yonaltirmaslik(self):
        self.client.force_login(self.ega)

        tashqi_manzil = "https://attacker.example/fake"

        # Xarajat qo‘shishda tashqi refererni tekshirish
        res_xarajat = self.client.post(
            reverse("xarajat_qoshish"),
            {"obyekt": self.obyekt.id},
            HTTP_REFERER=tashqi_manzil,
        )

        self.assertRedirects(
            res_xarajat,
            reverse("dashboard"),
        )

        # Avans qo‘shishda tashqi refererni tekshirish
        res_avans = self.client.post(
            reverse("avans_qoshish"),
            {
                "obyekt": self.obyekt.id,
                "summa": "100000",
                "valyuta": "UZS",
            },
            HTTP_REFERER=tashqi_manzil,
        )

        self.assertRedirects(
            res_avans,
            reverse("dashboard"),
        )

    def test_12_login_next_url_xavfsizligi(self):
        # Ichki sahifaga yo'naltirish ishlashi kerak
        res_safe = self.client.post(
            reverse("kirish"),
            {
                "telefon": self.ega.username,
                "parol": "password123",
                "next": reverse("profil"),
            },
        )

        self.assertRedirects(res_safe, reverse("profil"))

        self.client.logout()

        # Tashqi manzillar bloklanishi kerak
        zararli_manzillar = [
            "https://attacker.example/fake",
            "//attacker.example/fake",
        ]

        for manzil in zararli_manzillar:
            res = self.client.post(
                reverse("kirish"),
                {
                    "telefon": self.ega.username,
                    "parol": "password123",
                    "next": manzil,
                },
            )

            self.assertRedirects(res, reverse("dashboard"))
            self.client.logout()

    def test_13_register_next_url_xavfsizligi(self):
        # Yangi foydalanuvchi uchun haqiqiy OTP yaratamiz
        telefon = "998909998877"

        TelegramOTP.objects.create(
            telefon=telefon,
            telegram_id=987654321,
            kod="123456",
            ishlatilgan=False,
        )

        # Tashqi manzilga yo'naltirishga urinish
        res = self.client.post(
            reverse("royxatdan_otish"),
            {
                "ism": "Test User",
                "telefon": telefon,
                "otp_kod": "123456",
                "parol": "secret123",
                "parol2": "secret123",
                "next": "https://attacker.example/fake",
            },
        )

        # Tashqi manzil qabul qilinmasligi kerak
        self.assertRedirects(res, reverse("dashboard"))

        # Foydalanuvchi ro'yxatdan o'tgan bo'lishi kerak
        self.assertTrue(
            User.objects.filter(username=telefon).exists()
        )

    def test_14_logout_faqat_post_orqali(self):
        self.client.force_login(self.ega)

        # GET orqali logout ishlamasligi kerak
        res_get = self.client.get(reverse("chiqish"))

        self.assertEqual(res_get.status_code, 405)

        # Foydalanuvchi tizimdan chiqmagan bo'lishi kerak
        self.assertIn("_auth_user_id", self.client.session)

        # POST orqali logout ishlashi kerak
        res_post = self.client.post(reverse("chiqish"))

        self.assertRedirects(res_post, reverse("kirish"))

        # Session tozalangan bo'lishi kerak
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_15_logout_csrf_himoyasi(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.ega)

        # CSRF token olish uchun profil sahifasini ochamiz
        csrf_client.get(reverse("profil"))
        csrf_token = csrf_client.cookies["csrftoken"].value

        # CSRF tokensiz logout ishlamasligi kerak
        res = csrf_client.post(reverse("chiqish"))
        self.assertEqual(res.status_code, 403)
        self.assertIn("_auth_user_id", csrf_client.session)

        # To'g'ri CSRF token bilan logout ishlashi kerak
        res = csrf_client.post(
            reverse("chiqish"),
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertRedirects(res, reverse("kirish"))
        self.assertNotIn("_auth_user_id", csrf_client.session)

    def test_16_taklif_csrf_himoyasi(self):
        taklif = TaklifHavolasi.objects.create(
            obyekt=self.obyekt,
            yaratgan=self.ega,
            rol="usta",
        )

        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.begona)

        url = reverse("taklif_qabul_qilish", args=[taklif.token])

        # Tasdiqlash sahifasini ochib CSRF token olamiz
        res_get = csrf_client.get(url)
        self.assertEqual(res_get.status_code, 200)

        csrf_token = csrf_client.cookies["csrftoken"].value

        # Tokensiz taklifni qabul qilib bo'lmasligi kerak
        res_bad = csrf_client.post(url)
        self.assertEqual(res_bad.status_code, 403)

        self.assertFalse(
            ObyektAzosi.objects.filter(
                obyekt=self.obyekt,
                foydalanuvchi=self.begona,
            ).exists()
        )

        # To'g'ri token bilan taklif qabul qilinadi
        res_ok = csrf_client.post(
            url,
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertRedirects(
            res_ok,
            reverse("obyekt_detail", args=[self.obyekt.id]),
        )

        self.assertTrue(
            ObyektAzosi.objects.filter(
                obyekt=self.obyekt,
                foydalanuvchi=self.begona,
                rol="usta",
            ).exists()
        )
