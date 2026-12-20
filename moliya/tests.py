from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.core.cache import cache
from .views import otp_tekshir_va_tasdiqla, otp_cache_key

from django.core.cache import cache

from django.contrib.auth import get_user_model
import io
from unittest import mock

from django.test import Client, TestCase, override_settings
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


# Bu testlar ochiq ro'yxatdan o'tish rejimida yozilgan; yopiq rejim alohida tekshiriladi.
@override_settings(ROYXATDAN_OTISH_OCHIQ=True)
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

    def test_14a_anonim_chiqish_next_qoldirmaydi(self):
        # Sessiyasi tugagan foydalanuvchi "Chiqish"ni bossa, next=/chiqish/
        # qoldirilmasligi kerak (aks holda keyingi kirishda 405 chiqadi)
        res = self.client.post(reverse("chiqish"))
        self.assertRedirects(res, reverse("kirish"), fetch_redirect_response=False)

    def test_14b_next_chiqish_bolsa_405_bermaydi(self):
        res = self.client.post(
            reverse("kirish"),
            {"telefon": "998901112233", "parol": "password123", "next": reverse("chiqish")},
        )
        self.assertRedirects(res, reverse("dashboard"))
        self.assertIn("_auth_user_id", self.client.session)

    def test_14c_oddiy_next_ishlashda_davom_etadi(self):
        manzil = reverse("profil")
        res = self.client.post(
            reverse("kirish"),
            {"telefon": "998901112233", "parol": "password123", "next": manzil},
        )
        self.assertRedirects(res, manzil)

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

    def test_17_profil_sahifasi_va_login_himoyasi(self):
        # Login qilgan foydalanuvchi profilni ochishi mumkin
        self.client.force_login(self.ega)

        response = self.client.get(reverse("profil"))
        self.assertEqual(response.status_code, 200)

        # Login qilmagan foydalanuvchi profilga kira olmasligi kerak
        self.client.logout()

        response = self.client.get(reverse("profil"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("kirish"), response.url)

    def test_18_profil_ismni_ozgartirish(self):
        self.client.force_login(self.ega)

        # Ismni muvaffaqiyatli o'zgartirish
        response = self.client.post(
            reverse("profil"),
            {
                "amal": "ism",
                "ism": "Yangi Prorab",
            },
        )

        self.assertRedirects(response, reverse("profil"))

        self.ega.refresh_from_db()
        self.assertEqual(self.ega.first_name, "Yangi Prorab")

        # Bo'sh ism yuborilsa, eski ism saqlanishi kerak
        response = self.client.post(
            reverse("profil"),
            {
                "amal": "ism",
                "ism": "   ",
            },
        )

        self.assertRedirects(response, reverse("profil"))

        self.ega.refresh_from_db()
        self.assertEqual(self.ega.first_name, "Yangi Prorab")

    def test_19_profil_parolni_ozgartirish(self):
        self.client.force_login(self.ega)

        # Eski parol noto'g'ri bo'lsa, parol o'zgarmasligi kerak
        response = self.client.post(
            reverse("profil"),
            {
                "amal": "parol",
                "eski_parol": "notogri_parol",
                "yangi_parol": "Yangi123",
            },
        )

        self.assertRedirects(response, reverse("profil"))

        self.ega.refresh_from_db()
        self.assertTrue(self.ega.check_password("password123"))
        self.assertFalse(self.ega.check_password("Yangi123"))

        # Yangi parol 6 belgidan qisqa bo'lsa, rad etilishi kerak
        response = self.client.post(
            reverse("profil"),
            {
                "amal": "parol",
                "eski_parol": "password123",
                "yangi_parol": "123",
            },
        )

        self.assertRedirects(response, reverse("profil"))

        self.ega.refresh_from_db()
        self.assertTrue(self.ega.check_password("password123"))

        # To'g'ri eski parol va yangi parol bilan o'zgartirish
        response = self.client.post(
            reverse("profil"),
            {
                "amal": "parol",
                "eski_parol": "password123",
                "yangi_parol": "Yangi123",
            },
        )

        self.assertRedirects(response, reverse("profil"))

        self.ega.refresh_from_db()
        self.assertTrue(self.ega.check_password("Yangi123"))
        self.assertFalse(self.ega.check_password("password123"))

        # Parol o'zgargandan keyin foydalanuvchi login holatida qolishi kerak
        self.assertIn("_auth_user_id", self.client.session)

        # Yangi parol bilan qayta login qilish ham ishlashi kerak
        yangi_client = Client()
        login_ok = yangi_client.login(
            username=self.ega.username,
            password="Yangi123",
        )
        self.assertTrue(login_ok)

    def test_20_sozlamalar_sahifasi_va_login_himoyasi(self):
        self.client.force_login(self.ega)

        # Sozlamalar sahifasi ochilishi kerak
        response = self.client.get(reverse("sozlamalar"))

        self.assertEqual(response.status_code, 200)
        self.assertIn("kategoriyalar", response.context)

        # Foydalanuvchi faqat o'z kategoriyalarini ko'rishi kerak
        self.assertEqual(
            list(response.context["kategoriyalar"]),
            [self.kategoriya],
        )

        # Login qilmagan foydalanuvchi sozlamalarga kira olmasligi kerak
        self.client.logout()

        response = self.client.get(reverse("sozlamalar"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("kirish"), response.url)

    def test_21_kategoriya_yaratish_va_takrorlanishni_oldini_olish(self):
        self.client.force_login(self.ega)

        boshlangich_soni = Kategoriya.objects.filter(
            ega=self.ega
        ).count()

        # Yangi kategoriya yaratish
        response = self.client.post(
            reverse("sozlamalar"),
            {
                "nomi": "Elektr jihozlari",
            },
        )

        self.assertRedirects(response, reverse("sozlamalar"))

        self.assertTrue(
            Kategoriya.objects.filter(
                ega=self.ega,
                nomi="Elektr jihozlari",
            ).exists()
        )

        self.assertEqual(
            Kategoriya.objects.filter(ega=self.ega).count(),
            boshlangich_soni + 1,
        )

        # Bir xil kategoriya qayta yuborilsa, dublikat yaratilmasligi kerak
        response = self.client.post(
            reverse("sozlamalar"),
            {
                "nomi": "Elektr jihozlari",
            },
        )

        self.assertRedirects(response, reverse("sozlamalar"))

        self.assertEqual(
            Kategoriya.objects.filter(
                ega=self.ega,
                nomi="Elektr jihozlari",
            ).count(),
            1,
        )

        # Bo'sh kategoriya nomi qabul qilinmasligi kerak
        response = self.client.post(
            reverse("sozlamalar"),
            {
                "nomi": "   ",
            },
        )

        self.assertRedirects(response, reverse("sozlamalar"))

        self.assertFalse(
            Kategoriya.objects.filter(
                ega=self.ega,
                nomi="",
            ).exists()
        )

    def test_22_kategoriya_faqat_egasi_tomonidan_ochiriladi(self):
        self.client.force_login(self.ega)

        kategoriya = Kategoriya.objects.create(
            ega=self.ega,
            nomi="O'chiriladigan kategoriya",
        )

        # GET orqali kategoriya o'chirilmasligi kerak
        response = self.client.get(
            reverse("kategoriya_ochirish", args=[kategoriya.id])
        )

        self.assertRedirects(response, reverse("sozlamalar"))
        self.assertTrue(
            Kategoriya.objects.filter(pk=kategoriya.pk).exists()
        )

        # POST orqali kategoriya o'chirilishi kerak
        response = self.client.post(
            reverse("kategoriya_ochirish", args=[kategoriya.id])
        )

        self.assertRedirects(response, reverse("sozlamalar"))
        self.assertFalse(
            Kategoriya.objects.filter(pk=kategoriya.pk).exists()
        )

    def test_23_begona_foydalanuvchi_kategoriyani_ochira_olmaydi(self):
        # Kategoriya egasiga tegishli
        kategoriya = Kategoriya.objects.create(
            ega=self.ega,
            nomi="Shaxsiy kategoriya",
        )

        # Boshqa foydalanuvchi kategoriya o'chirishga urinadi
        self.client.force_login(self.begona)

        response = self.client.post(
            reverse("kategoriya_ochirish", args=[kategoriya.id])
        )

        # Faqat egasiga tegishli kategoriya topilishi kerak.
        self.assertEqual(response.status_code, 404)

        # Kategoriya o'chirilmagan bo'lishi kerak
        self.assertTrue(
            Kategoriya.objects.filter(pk=kategoriya.pk).exists()
        )


    def test_24_dashboard_faol_va_tugagan_filtrlari(self):
        tugagan = Obyekt.objects.create(
            nomi="Tugagan obyekt",
            ega=self.ega,
            faolmi=False,
        )

        self.client.force_login(self.ega)

        # Barcha obyektlar
        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["barchasi_soni"], 2)
        self.assertEqual(response.context["faol_soni"], 1)
        self.assertEqual(response.context["tugagan_soni"], 1)

        # Faqat faol obyektlar
        response = self.client.get(
            reverse("dashboard"),
            {"holat": "faol"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["holat"], "faol")

        faol_ids = [
            item["obyekt"].id
            for item in response.context["obyekt_royxat"]
        ]

        self.assertEqual(faol_ids, [self.obyekt.id])

        # Faqat tugagan obyektlar
        response = self.client.get(
            reverse("dashboard"),
            {"holat": "tugagan"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["holat"], "tugagan")

        tugagan_ids = [
            item["obyekt"].id
            for item in response.context["obyekt_royxat"]
        ]

        self.assertEqual(tugagan_ids, [tugagan.id])


    def test_25_obyekt_yaratish_va_egasiga_ruxsat_berish(self):
        self.client.force_login(self.ega)

        boshlangich_soni = Obyekt.objects.count()

        response = self.client.post(
            reverse("obyekt_qoshish"),
            {"nomi": "Yangi qurilish obyekti"},
        )

        self.assertRedirects(response, reverse("dashboard"))

        obyekt = Obyekt.objects.get(
            nomi="Yangi qurilish obyekti",
            ega=self.ega,
        )

        self.assertEqual(Obyekt.objects.count(), boshlangich_soni + 1)

        azo = ObyektAzosi.objects.get(
            obyekt=obyekt,
            foydalanuvchi=self.ega,
        )

        self.assertEqual(azo.rol, "egasi")
        self.assertTrue(azo.xarajat_korish)
        self.assertTrue(azo.avans_korish)
        self.assertTrue(azo.xarajat_qoshish)
        self.assertTrue(azo.avans_qoshish)
        self.assertTrue(azo.tahrirlash)
        self.assertTrue(azo.excel_yuklash)

        # Bo'sh nom bilan obyekt yaratilmasligi kerak
        response = self.client.post(
            reverse("obyekt_qoshish"),
            {"nomi": "   "},
        )

        self.assertRedirects(response, reverse("dashboard"))
        self.assertEqual(Obyekt.objects.count(), boshlangich_soni + 1)


    def test_26_obyekt_holatini_faqat_egasi_ozgartiradi(self):
        self.client.force_login(self.ega)

        # GET holatni o'zgartirmasligi kerak
        response = self.client.get(
            reverse("obyekt_holat_ozgartir", args=[self.obyekt.id])
        )

        self.assertRedirects(
            response,
            reverse("obyekt_detail", args=[self.obyekt.id]) + "?modal=guruh",
        )

        self.obyekt.refresh_from_db()
        self.assertTrue(self.obyekt.faolmi)

        # Birinchi POST faol obyektni tugatadi
        response = self.client.post(
            reverse("obyekt_holat_ozgartir", args=[self.obyekt.id])
        )

        self.assertRedirects(
            response,
            reverse("obyekt_detail", args=[self.obyekt.id]) + "?modal=guruh",
        )

        self.obyekt.refresh_from_db()
        self.assertFalse(self.obyekt.faolmi)

        # Ikkinchi POST qayta faollashtiradi
        self.client.post(
            reverse("obyekt_holat_ozgartir", args=[self.obyekt.id])
        )

        self.obyekt.refresh_from_db()
        self.assertTrue(self.obyekt.faolmi)

        # Usta obyekt holatini o'zgartira olmasligi kerak
        self.client.force_login(self.usta)

        response = self.client.post(
            reverse("obyekt_holat_ozgartir", args=[self.obyekt.id])
        )

        self.assertEqual(response.status_code, 403)

        self.obyekt.refresh_from_db()
        self.assertTrue(self.obyekt.faolmi)


    def test_27_azo_qoshish_va_takroriy_azolikni_oldini_olish(self):
        self.client.force_login(self.ega)

        # Begona foydalanuvchini usta sifatida qo'shish
        response = self.client.post(
            reverse("azo_qoshish", args=[self.obyekt.id]),
            {
                "telefon": "+998 90 000 11 22",
                "rol": "usta",
            },
        )

        self.assertRedirects(
            response,
            reverse("obyekt_detail", args=[self.obyekt.id]) + "?modal=guruh",
        )

        azo = ObyektAzosi.objects.get(
            obyekt=self.obyekt,
            foydalanuvchi=self.begona,
        )

        self.assertEqual(azo.rol, "usta")
        self.assertTrue(azo.xarajat_qoshish)
        self.assertFalse(azo.avans_qoshish)
        self.assertFalse(azo.tahrirlash)

        # Takroran qo'shishga urinish yangi a'zolik yaratmasligi kerak
        response = self.client.post(
            reverse("azo_qoshish", args=[self.obyekt.id]),
            {
                "telefon": self.begona.username,
                "rol": "klient",
            },
        )

        self.assertRedirects(
            response,
            reverse("obyekt_detail", args=[self.obyekt.id]) + "?modal=guruh",
        )

        self.assertEqual(
            ObyektAzosi.objects.filter(
                obyekt=self.obyekt,
                foydalanuvchi=self.begona,
            ).count(),
            1,
        )

        # Oldingi rol o'zgarmasligi kerak
        azo.refresh_from_db()
        self.assertEqual(azo.rol, "usta")

        # Ro'yxatdan o'tmagan foydalanuvchini qo'shib bo'lmaydi
        response = self.client.post(
            reverse("azo_qoshish", args=[self.obyekt.id]),
            {
                "telefon": "999999999",
                "rol": "klient",
            },
        )

        self.assertRedirects(
            response,
            reverse("obyekt_detail", args=[self.obyekt.id]) + "?modal=guruh",
        )

        self.assertFalse(
            User.objects.filter(username="999999999").exists()
        )


    def test_28_azo_ruxsatlarini_faqat_ega_ozgartiradi(self):
        self.client.force_login(self.ega)

        azo = ObyektAzosi.objects.get(
            obyekt=self.obyekt,
            foydalanuvchi=self.usta,
        )

        response = self.client.post(
            reverse("azo_ruxsat_ozgartir", args=[azo.id]),
            {
                "xarajat_korish": "on",
                "tahrirlash": "on",
            },
        )

        self.assertRedirects(
            response,
            reverse("obyekt_detail", args=[self.obyekt.id]) + "?modal=guruh",
        )

        azo.refresh_from_db()

        self.assertTrue(azo.xarajat_korish)
        self.assertFalse(azo.avans_korish)
        self.assertFalse(azo.xarajat_qoshish)
        self.assertFalse(azo.avans_qoshish)
        self.assertTrue(azo.tahrirlash)
        self.assertFalse(azo.excel_yuklash)

        # Obyekt egasining o'z ruxsatlari o'zgartirilmasligi kerak
        ega_azo = ObyektAzosi.objects.get(
            obyekt=self.obyekt,
            foydalanuvchi=self.ega,
        )

        self.client.post(
            reverse("azo_ruxsat_ozgartir", args=[ega_azo.id]),
            {},
        )

        ega_azo.refresh_from_db()

        self.assertTrue(ega_azo.xarajat_qoshish)
        self.assertTrue(ega_azo.avans_qoshish)
        self.assertTrue(ega_azo.tahrirlash)
        self.assertTrue(ega_azo.excel_yuklash)

        # Usta boshqa a'zoning ruxsatini o'zgartira olmasligi kerak
        klient_azo = ObyektAzosi.objects.get(
            obyekt=self.obyekt,
            foydalanuvchi=self.klient,
        )

        self.client.force_login(self.usta)

        response = self.client.post(
            reverse("azo_ruxsat_ozgartir", args=[klient_azo.id]),
            {"tahrirlash": "on"},
        )

        self.assertEqual(response.status_code, 403)

        klient_azo.refresh_from_db()
        self.assertFalse(klient_azo.tahrirlash)


    def test_29_azo_ochirish_va_egani_himoyalash(self):
        self.client.force_login(self.ega)

        usta_azo = ObyektAzosi.objects.get(
            obyekt=self.obyekt,
            foydalanuvchi=self.usta,
        )

        # GET orqali a'zo o'chirilmasligi kerak
        response = self.client.get(
            reverse("azo_ochirish", args=[usta_azo.id])
        )

        self.assertRedirects(
            response,
            reverse("obyekt_detail", args=[self.obyekt.id]) + "?modal=guruh",
        )

        self.assertTrue(
            ObyektAzosi.objects.filter(pk=usta_azo.pk).exists()
        )

        # POST orqali a'zoni o'chirish
        response = self.client.post(
            reverse("azo_ochirish", args=[usta_azo.id])
        )

        self.assertRedirects(
            response,
            reverse("obyekt_detail", args=[self.obyekt.id]) + "?modal=guruh",
        )

        self.assertFalse(
            ObyektAzosi.objects.filter(pk=usta_azo.pk).exists()
        )

        # Obyekt egasining a'zoligini o'chirib bo'lmasligi kerak
        ega_azo = ObyektAzosi.objects.get(
            obyekt=self.obyekt,
            foydalanuvchi=self.ega,
        )

        response = self.client.post(
            reverse("azo_ochirish", args=[ega_azo.id])
        )

        self.assertRedirects(
            response,
            reverse("obyekt_detail", args=[self.obyekt.id]) + "?modal=guruh",
        )

        self.assertTrue(
            ObyektAzosi.objects.filter(pk=ega_azo.pk).exists()
        )

        # Usta klientni o'chirishga urinsa, ruxsat berilmasligi kerak
        klient_azo = ObyektAzosi.objects.get(
            obyekt=self.obyekt,
            foydalanuvchi=self.klient,
        )

        self.client.force_login(self.usta)

        response = self.client.post(
            reverse("azo_ochirish", args=[klient_azo.id])
        )

        self.assertEqual(response.status_code, 403)

        self.assertTrue(
            ObyektAzosi.objects.filter(pk=klient_azo.pk).exists()
        )


    def test_30_avans_ochirish_va_log(self):
        avans = Avans.objects.create(
            obyekt=self.obyekt,
            summa=Decimal("750000"),
            valyuta="UZS",
            kiritgan_xodim=self.ega,
        )

        self.client.force_login(self.ega)

        # GET orqali o'chirilmasligi kerak
        response = self.client.get(
            reverse("avans_ochirish", args=[avans.id])
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Avans.objects.filter(pk=avans.id).exists())

        # POST orqali o'chirilishi kerak
        response = self.client.post(
            reverse("avans_ochirish", args=[avans.id])
        )
        self.assertRedirects(
            response,
            reverse("obyekt_detail", args=[self.obyekt.id]),
        )

        self.assertFalse(Avans.objects.filter(pk=avans.id).exists())

        self.assertTrue(
            AmalLogi.objects.filter(
                obyekt=self.obyekt,
                foydalanuvchi=self.ega,
                amal_turi="Avans o‘chirildi",
            ).exists()
        )

    def test_31_usta_avansni_ochira_olmaydi(self):
        avans = Avans.objects.create(
            obyekt=self.obyekt,
            summa=Decimal("500000"),
            valyuta="UZS",
            kiritgan_xodim=self.ega,
        )

        self.client.force_login(self.usta)

        response = self.client.post(
            reverse("avans_ochirish", args=[avans.id])
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(Avans.objects.filter(pk=avans.id).exists())

        self.assertFalse(
            AmalLogi.objects.filter(
                obyekt=self.obyekt,
                amal_turi="Avans o‘chirildi",
            ).exists()
        )

    def test_32_xarajat_bosh_qatorlar_va_default_qiymatlar(self):
        self.client.force_login(self.ega)

        response = self.client.post(
            reverse("xarajat_qoshish"),
            {
                "obyekt": self.obyekt.id,
                "mahsulot_nomi[]": ["   ", " Qum "],
            },
            HTTP_REFERER=f"http://testserver{reverse('obyekt_detail', args=[self.obyekt.id])}",
        )

        self.assertEqual(
            response.status_code,
            302,
        )

        self.assertRedirects(
            response,
            f"http://testserver{reverse('obyekt_detail', args=[self.obyekt.id])}",
        )


        # Bo'sh mahsulot qatori o'tkazib yuborilishi kerak
        self.assertEqual(
            Xarajat.objects.filter(obyekt=self.obyekt).count(),
            1,
        )

        xarajat = Xarajat.objects.get(obyekt=self.obyekt)

        self.assertEqual(xarajat.mahsulot_nomi, "Qum")
        self.assertEqual(xarajat.miqdor, Decimal("1"))
        self.assertEqual(xarajat.birlik, "dona")
        self.assertEqual(xarajat.dona_narxi, Decimal("0"))
        self.assertEqual(xarajat.jami_uzs, Decimal("0"))

        self.assertTrue(
            AmalLogi.objects.filter(
                obyekt=self.obyekt,
                amal_turi="Xarajat qo‘shildi",
            ).exists()
        )

    def test_33_xarajat_tahrirlash_get_va_ruxsat_himoyasi(self):
        xarajat = Xarajat.objects.create(
            obyekt=self.obyekt,
            mahsulot_nomi="Sement",
            miqdor=Decimal("10"),
            dona_narxi=Decimal("50000"),
            kiritgan_xodim=self.ega,
        )

        self.client.force_login(self.ega)

        # GET orqali tahrirlash bajarilmasligi kerak
        response = self.client.get(
            reverse("xarajat_tahrirlash", args=[xarajat.id])
        )

        self.assertEqual(response.status_code, 302)

        xarajat.refresh_from_db()
        self.assertEqual(xarajat.mahsulot_nomi, "Sement")

        # Usta tahrirlashga haqli emas
        self.client.force_login(self.usta)

        response = self.client.post(
            reverse("xarajat_tahrirlash", args=[xarajat.id]),
            {
                "mahsulot_nomi": "Yangi sement",
                "miqdor": "5",
                "dona_narxi": "60000",
            },
        )

        self.assertEqual(response.status_code, 403)

        xarajat.refresh_from_db()
        self.assertEqual(xarajat.mahsulot_nomi, "Sement")

    def test_34_avans_tahrirlash_va_valyuta_kursi(self):
        avans = Avans.objects.create(
            obyekt=self.obyekt,
            summa=Decimal("100"),
            valyuta="USD",
            kurs=Decimal("12000"),
            kiritgan_xodim=self.ega,
        )

        self.client.force_login(self.ega)

        # GET orqali ma'lumot o'zgarmasligi kerak
        response = self.client.get(
            reverse("avans_tahrirlash", args=[avans.id])
        )

        self.assertEqual(response.status_code, 302)

        avans.refresh_from_db()
        self.assertEqual(avans.summa_uzs, Decimal("1200000"))

        # Dollar kursini yangilash
        response = self.client.post(
            reverse("avans_tahrirlash", args=[avans.id]),
            {
                "summa": "200",
                "valyuta": "USD",
                "kurs": "13000",
                "izoh": "Yangi kurs",
            },
        )

        self.assertEqual(response.status_code, 302)

        avans.refresh_from_db()

        self.assertEqual(avans.summa, Decimal("200"))
        self.assertEqual(avans.kurs, Decimal("13000"))
        self.assertEqual(avans.summa_uzs, Decimal("2600000"))

        self.assertTrue(
            AmalLogi.objects.filter(
                obyekt=self.obyekt,
                amal_turi="Avans o‘zgartirildi",
            ).exists()
        )

        # Usta avansni tahrirlay olmasligi kerak
        self.client.force_login(self.usta)

        response = self.client.post(
            reverse("avans_tahrirlash", args=[avans.id]),
            {
                "summa": "999",
                "valyuta": "UZS",
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_35_obyekt_ochirish_get_va_ruxsat_himoyasi(self):
        self.client.force_login(self.ega)

        # GET obyektni o'chirmasligi kerak
        response = self.client.get(
            reverse("obyekt_ochirish", args=[self.obyekt.id])
        )

        self.assertRedirects(
            response,
            reverse("obyekt_detail", args=[self.obyekt.id]),
        )

        self.assertTrue(
            Obyekt.objects.filter(pk=self.obyekt.id).exists()
        )

        # Usta obyektni o'chira olmaydi
        self.client.force_login(self.usta)

        response = self.client.post(
            reverse("obyekt_ochirish", args=[self.obyekt.id])
        )

        self.assertEqual(response.status_code, 403)

        self.assertTrue(
            Obyekt.objects.filter(pk=self.obyekt.id).exists()
        )

    def test_36_taklif_yaratish_get_invalid_rol_va_ruxsat(self):
        self.client.force_login(self.ega)

        boshlangich = TaklifHavolasi.objects.filter(
            obyekt=self.obyekt
        ).count()

        # GET taklif yaratmasligi kerak
        response = self.client.get(
            reverse("taklif_yaratish", args=[self.obyekt.id])
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            TaklifHavolasi.objects.filter(obyekt=self.obyekt).count(),
            boshlangich,
        )

        # Noto'g'ri rol yuborilsa klient berilishi kerak
        response = self.client.post(
            reverse("taklif_yaratish", args=[self.obyekt.id]),
            {"rol": "noto'g'ri_rol"},
        )

        self.assertEqual(response.status_code, 302)

        taklif = TaklifHavolasi.objects.get(
            obyekt=self.obyekt
        )

        self.assertEqual(taklif.rol, "klient")
        self.assertTrue(taklif.yaroqlimi)

        # Usta taklif yarata olmaydi
        self.client.force_login(self.usta)

        response = self.client.post(
            reverse("taklif_yaratish", args=[self.obyekt.id]),
            {"rol": "usta"},
        )

        self.assertEqual(response.status_code, 403)

        self.assertEqual(
            TaklifHavolasi.objects.filter(obyekt=self.obyekt).count(),
            1,
        )

    def test_37_taklif_eskirgan_begona_va_oldin_azo_bolgan_user(self):
        self.client.force_login(self.begona)

        # Mavjud bo'lmagan token
        response = self.client.post(
            reverse("taklif_qabul_qilish", args=["mavjud-emas-token"])
        )

        self.assertRedirects(response, reverse("dashboard"))

        # Muddati tugagan taklif
        eski_taklif = TaklifHavolasi.objects.create(
            obyekt=self.obyekt,
            yaratgan=self.ega,
            rol="usta",
            tugash_vaqti=timezone.now() - timedelta(minutes=10),
        )

        response = self.client.post(
            reverse("taklif_qabul_qilish", args=[eski_taklif.token])
        )

        self.assertRedirects(response, reverse("dashboard"))

        self.assertFalse(
            ObyektAzosi.objects.filter(
                obyekt=self.obyekt,
                foydalanuvchi=self.begona,
            ).exists()
        )

        # Egasi o'ziga kelgan taklifni qabul qilsa
        ega_taklif = TaklifHavolasi.objects.create(
            obyekt=self.obyekt,
            yaratgan=self.ega,
            rol="usta",
        )

        self.client.force_login(self.ega)

        response = self.client.post(
            reverse("taklif_qabul_qilish", args=[ega_taklif.token])
        )

        self.assertRedirects(
            response,
            reverse("obyekt_detail", args=[self.obyekt.id]),
        )

        ega_taklif.refresh_from_db()
        self.assertTrue(ega_taklif.ishlatilgan)

        # Allaqachon a'zo bo'lgan foydalanuvchi taklifni qabul qilsa
        mavjud_taklif = TaklifHavolasi.objects.create(
            obyekt=self.obyekt,
            yaratgan=self.ega,
            rol="klient",
        )

        self.client.force_login(self.usta)

        response = self.client.post(
            reverse("taklif_qabul_qilish", args=[mavjud_taklif.token])
        )

        self.assertRedirects(
            response,
            reverse("obyekt_detail", args=[self.obyekt.id]),
        )

        mavjud_taklif.refresh_from_db()
        self.assertTrue(mavjud_taklif.ishlatilgan)

        azo = ObyektAzosi.objects.get(
            obyekt=self.obyekt,
            foydalanuvchi=self.usta,
        )

        # Oldingi roli saqlanishi kerak
        self.assertEqual(azo.rol, "usta")

    def test_38_royxatdan_otish_noto_gri_malumotlar(self):
        url = reverse("royxatdan_otish")

        # Bo'sh maydonlar
        response = self.client.post(
            url,
            {
                "ism": "",
                "telefon": "",
                "otp_kod": "",
                "parol": "",
                "parol2": "",
            },
        )
        self.assertEqual(response.status_code, 200)

        # Noto'g'ri telefon
        response = self.client.post(
            url,
            {
                "ism": "Test",
                "telefon": "12345678",
                "otp_kod": "123456",
                "parol": "secret123",
                "parol2": "secret123",
            },
        )
        self.assertEqual(response.status_code, 200)

        # Qisqa parol
        response = self.client.post(
            url,
            {
                "ism": "Test",
                "telefon": "998909111222",
                "otp_kod": "123456",
                "parol": "123",
                "parol2": "123",
            },
        )
        self.assertEqual(response.status_code, 200)

        # Mos kelmaydigan parollar
        response = self.client.post(
            url,
            {
                "ism": "Test",
                "telefon": "998909111222",
                "otp_kod": "123456",
                "parol": "secret123",
                "parol2": "secret456",
            },
        )
        self.assertEqual(response.status_code, 200)

        # Mavjud telefon raqami
        response = self.client.post(
            url,
            {
                "ism": "Test",
                "telefon": self.ega.username,
                "otp_kod": "123456",
                "parol": "secret123",
                "parol2": "secret123",
            },
        )
        self.assertEqual(response.status_code, 200)

        # Noto'g'ri OTP
        response = self.client.post(
            url,
            {
                "ism": "Test",
                "telefon": "998909111222",
                "otp_kod": "000000",
                "parol": "secret123",
                "parol2": "secret123",
            },
        )
        self.assertEqual(response.status_code, 200)

        self.assertFalse(
            User.objects.filter(username="998909111222").exists()
        )

    def test_39_login_noto_gri_parol_va_authenticated_redirect(self):
        url = reverse("kirish")

        # Login sahifasi
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

        # Noto'g'ri parol
        response = self.client.post(
            url,
            {
                "telefon": self.ega.username,
                "parol": "noto'g'ri_parol",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

        # To'g'ri login qilgandan keyin login sahifasiga qayta kira olmasligi
        self.client.force_login(self.ega)

        response = self.client.get(url)

        self.assertRedirects(response, reverse("dashboard"))

    def test_40_excel_umumiy_hisobot_va_manfiy_qoldiq(self):
        # Birinchi obyekt
        Avans.objects.create(
            obyekt=self.obyekt,
            summa=Decimal("1000"),
            valyuta="UZS",
            kiritgan_xodim=self.ega,
        )

        Xarajat.objects.create(
            obyekt=self.obyekt,
            mahsulot_nomi="Birinchi xarajat",
            miqdor=Decimal("1"),
            dona_narxi=Decimal("200"),
            kiritgan_xodim=self.ega,
        )

        # Ikkinchi obyekt
        ikkinchi_obyekt = Obyekt.objects.create(
            nomi="Ikkinchi qurilish",
            ega=self.ega,
        )

        Avans.objects.create(
            obyekt=ikkinchi_obyekt,
            summa=Decimal("100"),
            valyuta="UZS",
            kiritgan_xodim=self.ega,
        )

        Xarajat.objects.create(
            obyekt=ikkinchi_obyekt,
            mahsulot_nomi="Ikkinchi xarajat",
            miqdor=Decimal("1"),
            dona_narxi=Decimal("950"),
            kiritgan_xodim=self.ega,
        )

        # Excel'da avans o'zgarishi va o'chirilishi loglari
        AmalLogi.objects.create(
            obyekt=self.obyekt,
            foydalanuvchi=self.ega,
            amal_turi="Avans o‘zgartirildi",
            tavsilot="1000 so'mga o'zgartirildi",
        )

        AmalLogi.objects.create(
            obyekt=self.obyekt,
            foydalanuvchi=self.ega,
            amal_turi="Avans o‘chirildi",
            tavsilot="Eski avans o'chirildi",
        )

        self.client.force_login(self.ega)

        response = self.client.get(reverse("excel_export_all"))

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            response["Content-Type"],
        )

        self.assertIn(
            "barcha_obyektlar_hisobot.xlsx",
            response["Content-Disposition"],
        )

        wb = openpyxl.load_workbook(BytesIO(response.content))
        ws = wb.active

        qiymatlar = [
            cell.value
            for row in ws.iter_rows()
            for cell in row
            if cell.value is not None
        ]

        # Har ikkala obyekt ham eksport qilinishi kerak
        self.assertIn("Birinchi xarajat", qiymatlar)
        self.assertIn("Ikkinchi xarajat", qiymatlar)
        self.assertIn("OBYEKT: Ikkinchi qurilish", qiymatlar)

        # Ikkala obyekt uchun umumiy hisob
        self.assertIn("BARCHA OBYEKTLAR BO‘YICHA UMUMIY JAMI", qiymatlar)
        self.assertIn("UMUMIY YETMADI:", qiymatlar)

        # Umumiy avans 1100, umumiy xarajat 1150, farq -50
        self.assertIn(-50.0, qiymatlar)

        # Avans loglari ham Excel ichiga tushishi kerak
        self.assertTrue(
            any(
                "Avans o‘zgartirildi" in str(value)
                for value in qiymatlar
            )
        )

        self.assertTrue(
            any(
                "Avans o‘chirildi" in str(value)
                for value in qiymatlar
            )
        )

        # Birinchi obyektning musbat qoldig'i ham hisoblanishi kerak
        self.assertIn("QOLDIQ:", qiymatlar)

    def test_41_usta_excel_yuklab_olish_ruxsati_yuq(self):
        self.client.force_login(self.usta)

        response = self.client.get(
            reverse("excel_export_obyekt", args=[self.obyekt.id])
        )

        self.assertEqual(response.status_code, 403)

    def test_42_otp_bosh_kod_va_eski_lock_tozalanishi(self):
        telefon = "998901010101"
        ip = "192.0.2.50"

        # Bo'sh telefon yoki kod qabul qilinmasligi kerak
        natija = otp_tekshir_va_tasdiqla("", "123456", ip)
        self.assertEqual(natija["status"], "invalid")

        natija = otp_tekshir_va_tasdiqla(telefon, "", ip)
        self.assertEqual(natija["status"], "invalid")

        phone_ip = f"{telefon}:{ip}"

        phone_lock = otp_cache_key("lock:phone", phone_ip)
        ip_lock = otp_cache_key("lock:ip", ip)

        # Muddati o'tgan locklarni yaratamiz
        eski_vaqt = timezone.now().timestamp() - 30

        cache.set(phone_lock, eski_vaqt, timeout=600)
        cache.set(ip_lock, eski_vaqt, timeout=600)

        natija = otp_tekshir_va_tasdiqla(
            telefon,
            "000000",
            ip,
        )

        # Eski blokirovkadan keyin OTP noto'g'ri bo'lsa,
        # oddiy invalid holat qaytishi kerak
        self.assertEqual(natija["status"], "invalid")

        self.assertIsNone(cache.get(phone_lock))
        self.assertIsNone(cache.get(ip_lock))

    def test_43_superuser_barcha_obyektlarni_kora_oladi(self):
        boshqa_obyekt = Obyekt.objects.create(
            nomi="Begona foydalanuvchi obyekti",
            ega=self.begona,
        )

        admin = User.objects.create_superuser(
            username="998901119999",
            password="AdminPass123",
        )

        self.client.force_login(admin)

        # Superuser barcha obyektlarni ko'rishi kerak
        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["barchasi_soni"], 2)

        obyekt_ids = [
            item["obyekt"].id
            for item in response.context["obyekt_royxat"]
        ]

        self.assertIn(self.obyekt.id, obyekt_ids)
        self.assertIn(boshqa_obyekt.id, obyekt_ids)

        # Boshqa foydalanuvchining obyektini ham ochishi kerak
        response = self.client.get(
            reverse("obyekt_detail", args=[boshqa_obyekt.id])
        )

        self.assertEqual(response.status_code, 200)


class YangiImkoniyatlarTest(TestCase):
    """Hisob davrlari, Excel hisobotlar, taklif havolasi, yopiq ro'yxatdan o'tish."""

    def setUp(self):
        cache.clear()
        self.ega = User.objects.create_user(username="998901112233", password="password123", first_name="Bobur")
        self.usta = User.objects.create_user(username="998904445566", password="password123", first_name="Usta")
        self.obyekt = Obyekt.objects.create(nomi="Yunusobod", ega=self.ega)
        ObyektAzosi.objects.create(
            obyekt=self.obyekt, foydalanuvchi=self.ega, rol="egasi", **ObyektAzosi.standart_ruxsatlar("egasi")
        )
        ObyektAzosi.objects.create(
            obyekt=self.obyekt, foydalanuvchi=self.usta, rol="usta", **ObyektAzosi.standart_ruxsatlar("usta")
        )

    def _yozuvlar(self, avans, xarajat, nomi, sana=None):
        sana = sana or timezone.localdate()
        Avans.objects.create(obyekt=self.obyekt, summa=Decimal(avans), sana=sana, kiritgan_xodim=self.ega)
        Xarajat.objects.create(
            obyekt=self.obyekt, mahsulot_nomi=nomi, miqdor=Decimal("1"), dona_narxi=Decimal(xarajat),
            sana=sana, kiritgan_xodim=self.ega,
        )

    @staticmethod
    def _qiymatlar(ws):
        return [c.value for row in ws.iter_rows() for c in row if c.value is not None]

    def test_yozuvlar_joriy_davrga_tushadi(self):
        self._yozuvlar("1000", "300", "Sement")
        davr = self.obyekt.joriy_davr()
        self.assertEqual(davr.raqam, 1)
        self.assertEqual(davr.sarlavha, "1-davr")
        self.assertEqual(davr.qoldiq, Decimal("700"))
        self.assertEqual(self.obyekt.davrlar.count(), 1)

    def test_davrni_yopish_hisobni_noldan_boshlaydi(self):
        self._yozuvlar("1000", "300", "Sement")
        self.client.force_login(self.ega)
        res = self.client.post(reverse("davr_yopish", args=[self.obyekt.id]), {"yangi_nomi": "Dekabr"})
        self.assertRedirects(res, reverse("obyekt_detail", args=[self.obyekt.id]))

        eski, yangi = list(self.obyekt.davrlar.order_by("raqam"))
        self.assertIsNotNone(eski.yopilgan)
        self.assertEqual(eski.yopgan, self.ega)
        self.assertEqual(eski.qoldiq, Decimal("700"))
        self.assertTrue(yangi.ochiqmi)
        self.assertEqual(yangi.sarlavha, "Dekabr")
        self.assertEqual(yangi.qoldiq, Decimal("0"))
        # Butun loyiha jami o'zgarmaydi
        self.assertEqual(self.obyekt.qoldiq, Decimal("700"))
        # Yangi yozuv yangi davrga tushadi
        self._yozuvlar("50", "20", "Kabel")
        self.assertEqual(yangi.qoldiq, Decimal("30"))
        self.assertTrue(AmalLogi.objects.filter(obyekt=self.obyekt, amal_turi="Davr yopildi").exists())

        # Sahifa: joriy davr, eski davr va butun loyiha
        joriy = self.client.get(reverse("obyekt_detail", args=[self.obyekt.id]))
        self.assertContains(joriy, "Kabel")
        self.assertNotContains(joriy, "Sement")
        eski_sahifa = self.client.get(reverse("obyekt_detail", args=[self.obyekt.id]), {"davr": eski.id})
        self.assertContains(eski_sahifa, "Sement")
        self.assertNotContains(eski_sahifa, "Kabel")
        hammasi = self.client.get(reverse("obyekt_detail", args=[self.obyekt.id]), {"davr": "hammasi"})
        self.assertContains(hammasi, "Sement")
        self.assertContains(hammasi, "Kabel")

    def test_davrni_yopishda_qoldiqni_otkazish(self):
        self._yozuvlar("1000", "300", "Sement")
        self.client.force_login(self.ega)
        self.client.post(reverse("davr_yopish", args=[self.obyekt.id]), {"qoldiq_otkazish": "1"})
        yangi = self.obyekt.joriy_davr()
        self.assertEqual(yangi.raqam, 2)
        self.assertEqual(yangi.jami_avans, Decimal("700"))
        self.assertEqual(yangi.qoldiq, Decimal("700"))

        # Manfiy qoldiq qarz sifatida o'tadi
        Xarajat.objects.create(obyekt=self.obyekt, mahsulot_nomi="Usta", dona_narxi=Decimal("1000"))
        self.client.post(reverse("davr_yopish", args=[self.obyekt.id]), {"qoldiq_otkazish": "1"})
        uchinchi = self.obyekt.joriy_davr()
        self.assertEqual(uchinchi.raqam, 3)
        self.assertEqual(uchinchi.qoldiq, Decimal("-300"))

    def test_davrni_faqat_ega_yopadi(self):
        self.obyekt.joriy_davr()
        self.client.force_login(self.usta)
        res = self.client.post(reverse("davr_yopish", args=[self.obyekt.id]))
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.obyekt.davrlar.count(), 1)
        self.assertEqual(self.client.get(reverse("davr_yopish", args=[self.obyekt.id])).status_code, 405)

    def test_excel_bitta_davr_va_butun_loyiha(self):
        self._yozuvlar("1000", "300", "Sement")
        self.client.force_login(self.ega)
        self.client.post(reverse("davr_yopish", args=[self.obyekt.id]))
        self._yozuvlar("500", "100", "Kabel")
        ikkinchi = self.obyekt.joriy_davr()

        res = self.client.get(reverse("excel_export_obyekt", args=[self.obyekt.id]), {"davr": ikkinchi.id})
        self.assertEqual(res.status_code, 200)
        qiymatlar = self._qiymatlar(openpyxl.load_workbook(BytesIO(res.content)).active)
        self.assertIn("Kabel", qiymatlar)
        self.assertNotIn("Sement", qiymatlar)
        self.assertIn(400.0, qiymatlar)

        res = self.client.get(reverse("excel_export_obyekt", args=[self.obyekt.id]))
        qiymatlar = self._qiymatlar(openpyxl.load_workbook(BytesIO(res.content)).active)
        self.assertIn("Kabel", qiymatlar)
        self.assertIn("Sement", qiymatlar)
        self.assertIn("BUTUN LOYIHA BO‘YICHA JAMI (BARCHA DAVRLAR)", qiymatlar)
        self.assertIn(1100.0, qiymatlar)

        # Boshqa obyektning davri bilan so'rov 404
        boshqa = Obyekt.objects.create(nomi="Boshqa", ega=self.ega)
        res = self.client.get(
            reverse("excel_export_obyekt", args=[self.obyekt.id]), {"davr": boshqa.joriy_davr().id}
        )
        self.assertEqual(res.status_code, 404)

    def test_excel_umumiy_hisobot_sana_oraligi(self):
        bugun = timezone.localdate()
        self._yozuvlar("1000", "300", "Eski xarajat", sana=bugun - timedelta(days=60))
        self._yozuvlar("500", "100", "Yangi xarajat", sana=bugun)
        Obyekt.objects.create(nomi="Bo'sh obyekt", ega=self.ega)
        self.client.force_login(self.ega)

        res = self.client.get(
            reverse("excel_export_all"), {"dan": (bugun - timedelta(days=5)).isoformat(), "gacha": bugun.isoformat()}
        )
        self.assertEqual(res.status_code, 200)
        wb = openpyxl.load_workbook(BytesIO(res.content))
        qiymatlar = self._qiymatlar(wb.active)
        self.assertIn("Yangi xarajat", qiymatlar)
        self.assertNotIn("Eski xarajat", qiymatlar)
        self.assertNotIn("OBYEKT: Bo'sh obyekt", qiymatlar)
        self.assertIn("Xulosa", wb.sheetnames)
        xulosa = self._qiymatlar(wb["Xulosa"])
        self.assertIn("Yunusobod", xulosa)
        self.assertIn(400.0, xulosa)

        # Noto'g'ri sana e'tiborsiz qoldiriladi
        res = self.client.get(reverse("excel_export_all"), {"dan": "xato"})
        self.assertEqual(res.status_code, 200)

    def test_taklif_havolasi_fetch_orqali(self):
        self.client.force_login(self.ega)
        res = self.client.post(
            reverse("taklif_yaratish", args=[self.obyekt.id]), {"rol": "usta"}, HTTP_X_REQUESTED_WITH="fetch"
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["ok"])
        taklif = TaklifHavolasi.objects.get(token=data["token"])
        self.assertEqual(taklif.rol, "usta")
        self.assertTrue(data["url"].endswith(f"/join/{taklif.token}/"))

        # Oddiy forma: A'zolar oynasi qayta ochiladi
        res = self.client.post(reverse("taklif_yaratish", args=[self.obyekt.id]), {"rol": "klient"})
        self.assertRedirects(res, reverse("obyekt_detail", args=[self.obyekt.id]) + "?modal=guruh")

    def test_stiker_qoldiqqa_qarab(self):
        self.client.force_login(self.ega)
        url = reverse("obyekt_detail", args=[self.obyekt.id])
        self.assertContains(self.client.get(url), "Nolda")
        self._yozuvlar("1000", "300", "Sement")
        self.assertContains(self.client.get(url), "Foydada")
        Xarajat.objects.create(obyekt=self.obyekt, mahsulot_nomi="Usta", dona_narxi=Decimal("5000"))
        self.assertContains(self.client.get(url), "Zararda")

    def test_tarix_yozuvlari_oqishga_qulay(self):
        self.client.force_login(self.ega)
        self.client.post(reverse("avans_qoshish"), {"obyekt": self.obyekt.id, "summa": "5000000", "valyuta": "UZS"})
        self.client.post(reverse("xarajat_qoshish"), {
            "obyekt": self.obyekt.id, "mahsulot_nomi[]": ["Sement"], "miqdor[]": ["120"],
            "birlik[]": ["qop"], "dona_narxi[]": ["68000"],
        })
        loglar = list(AmalLogi.objects.filter(obyekt=self.obyekt).values_list("tavsilot", flat=True))
        self.assertIn("5 000 000 so‘m", loglar)
        self.assertIn("Sement — 120 qop × 68 000 = 8 160 000 so‘m", loglar)
        self.assertFalse(any("«" in l for l in loglar))

    def test_summa_nuqta_bilan_yoziladi(self):
        self.client.force_login(self.ega)
        self.client.post(reverse("avans_qoshish"), {"obyekt": self.obyekt.id, "summa": "5.000.000", "valyuta": "UZS"})
        self.client.post(reverse("avans_qoshish"), {
            "obyekt": self.obyekt.id, "summa": "500", "valyuta": "USD", "kurs": "12.800",
        })
        self.client.post(reverse("xarajat_qoshish"), {
            "obyekt": self.obyekt.id, "mahsulot_nomi[]": ["Sement", "Qum"], "miqdor[]": ["2,5", "1"],
            "birlik[]": ["tonna", "dona"], "dona_narxi[]": ["1.250.000", "300.000,50"],
        })
        self.assertEqual(Avans.objects.get(valyuta="UZS").summa, Decimal("5000000"))
        self.assertEqual(Avans.objects.get(valyuta="USD").kurs, Decimal("12800"))
        sement = Xarajat.objects.get(mahsulot_nomi="Sement")
        self.assertEqual((sement.miqdor, sement.dona_narxi), (Decimal("2.5"), Decimal("1250000")))
        self.assertEqual(Xarajat.objects.get(mahsulot_nomi="Qum").dona_narxi, Decimal("300000.50"))

        # Tahrirlashda ham
        self.client.post(reverse("xarajat_tahrirlash", args=[sement.id]), {
            "mahsulot_nomi": "Sement", "miqdor": "3", "birlik": "tonna", "dona_narxi": "1.300.000",
        })
        sement.refresh_from_db()
        self.assertEqual(sement.dona_narxi, Decimal("1300000"))

    def test_eski_tarix_yozuvlari_qoshtirnoqsiz(self):
        from moliya.templatetags.ui import log_matn_tozalash
        self.assertEqual(
            log_matn_tozalash("«Sement»: 120 qop × 68 000 = 8 160 000 so‘m"),
            "Sement — 120 qop × 68 000 = 8 160 000 so‘m",
        )
        self.assertEqual(log_matn_tozalash("«Qum» o‘chirildi: 5 000 so‘m"), "Qum — 5 000 so‘m")


class UstaKursHavolaTest(TestCase):
    """Usta haqi, avtomatik dollar kursi va taklif havolasini bekor qilish."""

    def setUp(self):
        cache.clear()
        self.ega = User.objects.create_user(username="998901112233", password="password123", first_name="Bobur")
        self.usta = User.objects.create_user(username="998904445566", password="password123", first_name="Usta")
        self.obyekt = Obyekt.objects.create(nomi="Yunusobod", ega=self.ega)
        for user, rol in ((self.ega, "egasi"), (self.usta, "usta")):
            ObyektAzosi.objects.create(
                obyekt=self.obyekt, foydalanuvchi=user, rol=rol, **ObyektAzosi.standart_ruxsatlar(rol)
            )
        self.client.force_login(self.ega)

    def tearDown(self):
        cache.clear()

    def test_usta_haqi_yoziladi_va_jamlanadi(self):
        url = reverse("xarajat_qoshish")
        for summa in ("4.500.000", "1.500.000"):
            self.client.post(url, {
                "obyekt": self.obyekt.id, "tur": "usta", "usta": "Akmal usta",
                "ish_nomi": "Kafel yotqizish", "usta_summa": summa,
            })
        self.client.post(url, {"obyekt": self.obyekt.id, "tur": "usta", "usta": "Bobur", "usta_summa": "700.000"})
        # Ismsiz yoki summasiz yozilmaydi
        self.client.post(url, {"obyekt": self.obyekt.id, "tur": "usta", "usta": "", "usta_summa": "100"})

        self.assertEqual(Xarajat.objects.filter(obyekt=self.obyekt).count(), 3)
        x = Xarajat.objects.filter(usta="Bobur").get()
        self.assertEqual((x.mahsulot_nomi, x.birlik, x.jami_uzs), ("Usta haqi", "xizmat", Decimal("700000")))

        res = self.client.get(reverse("obyekt_detail", args=[self.obyekt.id]))
        ustalar = res.context["ustalar"]
        self.assertEqual(ustalar[0]["usta"], "Akmal usta")
        self.assertEqual(ustalar[0]["jami"], Decimal("6000000"))
        self.assertEqual(ustalar[0]["soni"], 2)
        self.assertEqual(res.context["ustalar_jami"], Decimal("6700000"))
        self.assertContains(res, "Usta haqlari")
        self.assertIn("Akmal usta — Kafel yotqizish: 4 500 000 so‘m",
                      AmalLogi.objects.values_list("tavsilot", flat=True))

    def test_tahrirlashda_kategoriya_saqlanadi_usta_ozgaradi(self):
        kat = Kategoriya.objects.create(ega=self.ega, nomi="Material")
        x = Xarajat.objects.create(obyekt=self.obyekt, mahsulot_nomi="Sement", dona_narxi=Decimal("1000"), kategoriya=kat)
        self.client.post(reverse("xarajat_tahrirlash", args=[x.id]), {
            "mahsulot_nomi": "Sement", "miqdor": "1", "birlik": "dona", "dona_narxi": "1.000", "usta": "Akmal",
        })
        x.refresh_from_db()
        self.assertEqual((x.kategoriya_id, x.usta), (kat.id, "Akmal"))

    def test_excelda_usta_ustuni(self):
        Xarajat.objects.create(obyekt=self.obyekt, mahsulot_nomi="Kafel", usta="Akmal", dona_narxi=Decimal("1000"))
        res = self.client.get(reverse("excel_export_obyekt", args=[self.obyekt.id]))
        ws = openpyxl.load_workbook(io.BytesIO(res.content)).active
        qiymatlar = [c.value for row in ws.iter_rows() for c in row]
        self.assertIn("Usta", qiymatlar)
        self.assertIn("Akmal", qiymatlar)

    @mock.patch("moliya.kurs._cbu_dan_olish")
    def test_dollar_kursi_avtomatik(self, cbu):
        cbu.return_value = {"kurs": "12850.25", "sana": "18.12.2026", "manba": "Markaziy bank"}
        javob = self.client.get(reverse("dollar_kursi")).json()
        self.assertEqual(javob, {"ok": True, "kurs": "12850.25", "sana": "18.12.2026", "manba": "Markaziy bank"})

        # Kurs yozilmasa, Markaziy bank kursi olinadi; yozilsa, o'shanisi
        self.client.post(reverse("avans_qoshish"), {"obyekt": self.obyekt.id, "summa": "100", "valyuta": "USD"})
        self.client.post(reverse("avans_qoshish"), {"obyekt": self.obyekt.id, "summa": "200", "valyuta": "USD", "kurs": "13.000"})
        self.assertEqual(Avans.objects.get(summa=100).kurs, Decimal("12850.25"))
        self.assertEqual(Avans.objects.get(summa=200).kurs, Decimal("13000"))
        self.assertEqual(cbu.call_count, 1)  # keshdan olinadi

    @mock.patch("moliya.kurs._cbu_dan_olish", side_effect=OSError("tarmoq yo‘q"))
    def test_dollar_kursi_sayt_ishlamasa(self, cbu):
        self.assertEqual(self.client.get(reverse("dollar_kursi")).json(), {"ok": False})
        Avans.objects.create(obyekt=self.obyekt, summa=Decimal("10"), valyuta="USD", kurs=Decimal("12700"))
        cache.clear()
        javob = self.client.get(reverse("dollar_kursi")).json()
        self.assertEqual((javob["kurs"], javob["manba"]), ("12700.00", "oxirgi avans"))

    def test_kurs_formati(self):
        from moliya import kurs as kurs_moduli

        class Javob(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        matn = b'[{"id":69,"Code":"840","Ccy":"USD","Nominal":"1","Rate":"12345.67","Date":"18.12.2026"}]'
        with mock.patch("moliya.kurs.urllib.request.urlopen", return_value=Javob(matn)):
            self.assertEqual(kurs_moduli._cbu_dan_olish(),
                             {"kurs": "12345.67", "sana": "18.12.2026", "manba": "Markaziy bank"})

    def test_taklif_havolasini_bekor_qilish(self):
        taklif = TaklifHavolasi.objects.create(obyekt=self.obyekt, yaratgan=self.ega, rol="klient", token="abc123")
        url = reverse("taklif_bekor", args=[taklif.token])
        self.assertEqual(self.client.get(url).status_code, 405)

        self.client.force_login(self.usta)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertTrue(TaklifHavolasi.objects.filter(pk=taklif.pk).exists())

        self.client.force_login(self.ega)
        javob = self.client.post(url, HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(javob.json(), {"ok": True})
        self.assertFalse(TaklifHavolasi.objects.filter(pk=taklif.pk).exists())
        self.assertEqual(self.client.get(reverse("taklif_qabul_qilish", args=["abc123"])).status_code in (302, 404), True)


@override_settings(ROYXATDAN_OTISH_OCHIQ=False)
class YopiqRoyxatdanOtishTest(TestCase):
    def setUp(self):
        cache.clear()
        self.ega = User.objects.create_user(username="998901112233", password="password123")
        self.obyekt = Obyekt.objects.create(nomi="Yunusobod", ega=self.ega)

    def test_taklifsiz_royxatdan_otib_bolmaydi(self):
        res = self.client.get(reverse("royxatdan_otish"))
        self.assertEqual(res.status_code, 403)
        self.assertContains(res, "Faqat taklif orqali", status_code=403)

        TelegramOTP.objects.create(telefon="998909998877", telegram_id=1, kod="123456")
        res = self.client.post(reverse("royxatdan_otish"), {
            "ism": "Begona", "telefon": "998909998877", "otp_kod": "123456", "parol": "parol123", "parol2": "parol123",
        })
        self.assertEqual(res.status_code, 403)
        self.assertFalse(User.objects.filter(username="998909998877").exists())

        kirish = self.client.get(reverse("kirish"))
        self.assertNotContains(kirish, reverse("royxatdan_otish"))

    def test_taklif_havolasi_bilan_royxatdan_otish_ochiq(self):
        taklif = TaklifHavolasi.objects.create(obyekt=self.obyekt, yaratgan=self.ega, rol="usta")
        join = reverse("taklif_qabul_qilish", args=[taklif.token])
        res = self.client.get(reverse("royxatdan_otish"), {"next": join})
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Akkaunt yaratish")
        self.assertContains(self.client.get(reverse("kirish"), {"next": join}), reverse("royxatdan_otish"))

        # Ishlatilgan havola endi ruxsat bermaydi
        taklif.ishlatilgan = True
        taklif.save()
        self.assertEqual(self.client.get(reverse("royxatdan_otish"), {"next": join}).status_code, 403)


@override_settings(TELEGRAM_BOT_TOKEN="test-token")
class KlientMinusXabariTest(TestCase):
    """Hisob minusga tushganda faqat klientga Telegram xabar boradi."""

    def setUp(self):
        self.ega = User.objects.create_user(username="998901112233", password="password123", first_name="Bobur")
        self.klient = User.objects.create_user(username="998907778899", password="password123", first_name="Jamshid")
        self.usta = User.objects.create_user(username="998904445566", password="password123", first_name="Usta")
        self.obyekt = Obyekt.objects.create(nomi="Yunusobod", ega=self.ega)
        for user, rol in ((self.ega, "egasi"), (self.klient, "klient"), (self.usta, "usta")):
            ObyektAzosi.objects.create(
                obyekt=self.obyekt, foydalanuvchi=user, rol=rol, **ObyektAzosi.standart_ruxsatlar(rol)
            )
            TelegramOTP.objects.create(telefon=user.username, telegram_id=int(user.username[-6:]), kod="111111")
        self.client.force_login(self.ega)
        Avans.objects.create(obyekt=self.obyekt, sana=timezone.localdate(), summa=Decimal("10000000"),
                             kiritgan_xodim=self.ega)
        patcher = mock.patch("moliya.telegram_xabar.fonda_ishlat", side_effect=lambda f, *a: f(*a))
        patcher.start()
        self.addCleanup(patcher.stop)

    def xarajat(self, narx, nomi="Armatura"):
        return self.client.post(reverse("xarajat_qoshish"), {
            "obyekt": self.obyekt.id, "mahsulot_nomi[]": nomi, "miqdor[]": "1",
            "birlik[]": "dona", "dona_narxi[]": narx,
        })

    def test_minusga_tushganda_faqat_klientga_bir_marta(self):
        with mock.patch("moliya.telegram_xabar._yubor", return_value=True) as yubor:
            self.xarajat("4.000.000")              # qoldiq 6 mln, xabar yo'q
            self.assertEqual(yubor.call_count, 0)

            self.xarajat("11.600.000")             # qoldiq -5,6 mln, xabar
            self.assertEqual(yubor.call_count, 1)
            chat_id, matn = yubor.call_args.args
            self.assertEqual(chat_id, 778899)       # faqat klient
            self.assertIn("Yunusobod: hisob minusga tushdi.", matn)
            self.assertIn("Qoldiq: −5.600.000 so‘m", matn)
            self.assertIn("Oxirgi xarajat: Armatura — 11.600.000 so‘m", matn)
            self.assertIn(f"http://testserver/obyekt/{self.obyekt.id}/", matn)

            self.xarajat("100.000")                # allaqachon minusda: takror yo'q
            self.assertEqual(yubor.call_count, 1)

        self.assertTrue(AmalLogi.objects.filter(amal_turi="Klientga xabar", tavsilot__contains="Jamshid").exists())

    def test_avans_ochirilsa_ham_xabar(self):
        self.xarajat("8.000.000")
        avans = Avans.objects.get(obyekt=self.obyekt)
        with mock.patch("moliya.telegram_xabar._yubor", return_value=True) as yubor:
            self.client.post(reverse("avans_ochirish", args=[avans.id]))
        self.assertEqual(yubor.call_count, 1)
        self.assertIn("avans o‘chirildi", yubor.call_args.args[1])

    def test_qoldiqni_korolmaydigan_yoki_telegramsiz_klientga_bormaydi(self):
        ObyektAzosi.objects.filter(foydalanuvchi=self.klient).update(avans_korish=False)
        with mock.patch("moliya.telegram_xabar._yubor", return_value=True) as yubor:
            self.xarajat("12.000.000")
        self.assertEqual(yubor.call_count, 0)
        self.assertFalse(AmalLogi.objects.filter(amal_turi="Klientga xabar").exists())

    def test_telegram_ishlamasa_sayt_buzilmaydi(self):
        with mock.patch("moliya.telegram_xabar.urllib.request.urlopen", side_effect=OSError("tarmoq yo'q")):
            res = self.xarajat("12.000.000")
        self.assertEqual(res.status_code, 302)
        self.assertEqual(Xarajat.objects.filter(obyekt=self.obyekt).count(), 1)


class PdfHisobotTest(TestCase):
    """PDF hisobot: fayl to'g'ri chiqadi va ruxsat Excel bilan bir xil tekshiriladi."""

    def setUp(self):
        self.ega = User.objects.create_user(username="998901112233", password="password123", first_name="Bobur")
        self.begona = User.objects.create_user(username="998900000000", password="password123")
        self.obyekt = Obyekt.objects.create(nomi="Yunusobod ‘4’", ega=self.ega)
        ObyektAzosi.objects.create(
            obyekt=self.obyekt, foydalanuvchi=self.ega, rol="egasi", **ObyektAzosi.standart_ruxsatlar("egasi")
        )
        Avans.objects.create(obyekt=self.obyekt, sana=timezone.localdate(), summa=Decimal("5000000"),
                             kiritgan_xodim=self.ega)
        Xarajat.objects.create(obyekt=self.obyekt, sana=timezone.localdate(), mahsulot_nomi="Sement",
                               miqdor=Decimal("2.5"), birlik="qop", dona_narxi=Decimal("68000"),
                               usta="Akmal usta", kiritgan_xodim=self.ega)

    def test_pdf_yuklanadi_va_modal_tugmasi_bor(self):
        self.client.force_login(self.ega)
        res = self.client.get(reverse("pdf_export_obyekt", args=[self.obyekt.id]))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "application/pdf")
        self.assertTrue(res.content.startswith(b"%PDF"))
        self.assertIn("attachment", res["Content-Disposition"])
        davr = self.obyekt.joriy_davr()
        res = self.client.get(reverse("pdf_export_obyekt", args=[self.obyekt.id]), {"davr": davr.id})
        self.assertEqual(res.status_code, 200)
        sahifa = self.client.get(reverse("obyekt_detail", args=[self.obyekt.id]))
        self.assertContains(sahifa, "PDF: butun loyiha")
        self.assertContains(sahifa, reverse("pdf_export_obyekt", args=[self.obyekt.id]))

    def test_begona_odamga_pdf_berilmaydi(self):
        self.client.force_login(self.begona)
        res = self.client.get(reverse("pdf_export_obyekt", args=[self.obyekt.id]))
        self.assertEqual(res.status_code, 403)
