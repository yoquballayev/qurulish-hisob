from datetime import timedelta
from decimal import Decimal
from io import BytesIO



from django.core.cache import cache
from .views import otp_tekshir_va_tasdiqla, otp_cache_key

from django.core.cache import cache

from django.contrib.auth import get_user_model
from django.test import TestCase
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
        self.client.post(reverse("taklif_yaratish", args=[self.obyekt.id]), {"rol": "usta"})
        taklif = TaklifHavolasi.objects.filter(obyekt=self.obyekt).first()
        self.assertIsNotNone(taklif)
        self.assertTrue(taklif.yaroqlimi)

        # Begona foydalanuvchi havola orqali kiradi
        self.client.force_login(self.begona)
        res_join = self.client.get(f"/join/{taklif.token}/")
        self.assertRedirects(res_join, reverse("obyekt_detail", args=[self.obyekt.id]))
        self.assertTrue(
            ObyektAzosi.objects.filter(obyekt=self.obyekt, foydalanuvchi=self.begona, rol="usta").exists()
        )

        # Ikkinchi marta ishlatilmasligi kerak
        taklif.refresh_from_db()
        self.assertTrue(taklif.ishlatilgan)
        self.assertFalse(taklif.yaroqlimi)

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
