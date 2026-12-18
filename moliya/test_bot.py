
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from asgiref.sync import async_to_sync
from django.test import TestCase
from django.utils import timezone

from moliya.models import TelegramOTP
import bot as telegram_bot


class TelegramBotTests(TestCase):

    def make_message(
        self,
        phone="+998 90 123 45 67",
        chat_type="private",
        user_id=123456,
        contact_user_id=123456,
    ):
        return SimpleNamespace(
            chat=SimpleNamespace(type=chat_type),
            from_user=SimpleNamespace(id=user_id),
            contact=SimpleNamespace(
                phone_number=phone,
                user_id=contact_user_id,
            ),
            answer=AsyncMock(),
        )

    def test_01_telefon_tozalash(self):
        self.assertEqual(
            telegram_bot.telefon_tozalash("+998 90 123 45 67"),
            "998901234567",
        )

        self.assertEqual(
            telegram_bot.telefon_tozalash("90 123 45 67"),
            "998901234567",
        )

        self.assertEqual(
            telegram_bot.telefon_tozalash("998901234567"),
            "998901234567",
        )

        self.assertEqual(
            telegram_bot.telefon_tozalash("abc"),
            "",
        )

        self.assertEqual(
            telegram_bot.telefon_tozalash(None),
            "",
        )

    def test_02_otp_muvaffaqiyatli_yaratish_va_eski_kodni_bekor_qilish(self):
        telefon = "998901234567"
        telegram_id = 123456

        eski_otp = TelegramOTP.objects.create(
            telefon=telefon,
            telegram_id=telegram_id,
            kod="111111",
            ishlatilgan=False,
        )

        TelegramOTP.objects.filter(pk=eski_otp.pk).update(
            yaratilgan_sana=timezone.now() - timedelta(minutes=2)
        )

        with patch.object(
            telegram_bot.secrets,
            "randbelow",
            return_value=123456,
        ):
            natija = async_to_sync(telegram_bot.otp_yaratish)(
                telefon,
                telegram_id,
            )

        self.assertTrue(natija["ok"])
        self.assertEqual(natija["kod"], "223456")
        self.assertEqual(len(natija["kod"]), 6)

        eski_otp.refresh_from_db()
        self.assertTrue(eski_otp.ishlatilgan)

        yangi_otp = TelegramOTP.objects.get(
            telefon=telefon,
            kod="223456",
        )

        self.assertFalse(yangi_otp.ishlatilgan)
        self.assertEqual(yangi_otp.telegram_id, telegram_id)

    def test_03_otp_60_soniyalik_cheklov(self):
        telefon = "998901112233"
        telegram_id = 555001

        otp = TelegramOTP.objects.create(
            telefon=telefon,
            telegram_id=telegram_id,
            kod="123456",
            ishlatilgan=False,
        )

        TelegramOTP.objects.filter(pk=otp.pk).update(
            yaratilgan_sana=timezone.now() - timedelta(seconds=20)
        )

        natija = async_to_sync(telegram_bot.otp_yaratish)(
            telefon,
            telegram_id,
        )

        self.assertFalse(natija["ok"])
        self.assertEqual(natija["reason"], "cooldown")
        self.assertGreater(natija["wait"], 0)
        self.assertLessEqual(natija["wait"], 60)

        self.assertEqual(
            TelegramOTP.objects.filter(telefon=telefon).count(),
            1,
        )

    def test_04_otp_10_daqiqada_uchta_limit(self):
        telefon = "998902223344"
        telegram_id = 555002

        now = timezone.now()

        for i in range(3):
            otp = TelegramOTP.objects.create(
                telefon=telefon,
                telegram_id=telegram_id,
                kod=f"12345{i}",
                ishlatilgan=True,
            )

            TelegramOTP.objects.filter(pk=otp.pk).update(
                yaratilgan_sana=now - timedelta(minutes=9 - i)
            )

        natija = async_to_sync(telegram_bot.otp_yaratish)(
            telefon,
            telegram_id,
        )

        self.assertFalse(natija["ok"])
        self.assertEqual(natija["reason"], "limit")
        self.assertGreater(natija["wait"], 0)

        # Limit ishlaganda yangi OTP yaratilmasligi kerak
        self.assertEqual(
            TelegramOTP.objects.filter(telefon=telefon).count(),
            3,
        )

    def test_05_start_handler_javob_beradi(self):
        message = SimpleNamespace(
            answer=AsyncMock(),
        )

        async_to_sync(telegram_bot.start_handler)(message)

        message.answer.assert_awaited_once()

        matn = message.answer.await_args.args[0]
        kwargs = message.answer.await_args.kwargs

        self.assertIn("BOBUR'S PROJECT", matn)
        self.assertEqual(kwargs["parse_mode"], "HTML")
        self.assertIsNotNone(kwargs["reply_markup"])

    def test_06_notogri_kontakt_va_guruhdan_kelgan_kontakt_rad_etiladi(self):
        with patch.object(
            telegram_bot,
            "otp_yaratish",
            new_callable=AsyncMock,
        ) as otp_mock:

            # Boshqa odamning telefon raqami
            message = self.make_message(
                contact_user_id=999999,
            )

            async_to_sync(telegram_bot.contact_handler)(message)

            message.answer.assert_awaited_once()

            self.assertIn(
                "sizning telefon raqamingiz emas",
                message.answer.await_args.args[0].lower(),
            )

            # Telegram guruhidan kontakt kelganda e'tiborsiz qoldiriladi
            group_message = self.make_message(
                chat_type="group",
            )

            async_to_sync(telegram_bot.contact_handler)(group_message)

            group_message.answer.assert_not_awaited()

            # OTP yaratish funksiyasi chaqirilmasligi kerak
            otp_mock.assert_not_awaited()

    def test_07_oz_kontakti_orqali_otp_olish(self):
        message = self.make_message()

        with patch.object(
            telegram_bot,
            "otp_yaratish",
            new_callable=AsyncMock,
            return_value={
                "ok": True,
                "kod": "654321",
            },
        ) as otp_mock:

            async_to_sync(telegram_bot.contact_handler)(message)

        otp_mock.assert_awaited_once_with(
            "998901234567",
            123456,
        )

        message.answer.assert_awaited_once()

        javob = message.answer.await_args.args[0]

        self.assertIn("998901234567", javob)
        self.assertIn("654321", javob)
        self.assertIn("5 daqiqa", javob)

    def test_08_telefon_aniqlanmasa_otp_yaratilmaydi(self):
        message = self.make_message(phone="abc")

        with patch.object(
            telegram_bot,
            "otp_yaratish",
            new_callable=AsyncMock,
        ) as otp_mock:

            async_to_sync(telegram_bot.contact_handler)(message)

        otp_mock.assert_not_awaited()
        message.answer.assert_awaited_once()

        self.assertIn(
            "telefon raqamni aniqlab bo‘lmadi",
            message.answer.await_args.args[0].lower(),
        )

    def test_09_bot_cooldown_va_limit_xabarlarini_yuboradi(self):
        message_cooldown = self.make_message()
        message_limit = self.make_message()

        with patch.object(
            telegram_bot,
            "otp_yaratish",
            new_callable=AsyncMock,
            side_effect=[
                {
                    "ok": False,
                    "reason": "cooldown",
                    "wait": 35,
                },
                {
                    "ok": False,
                    "reason": "limit",
                    "wait": 240,
                },
            ],
        ) as otp_mock:

            async_to_sync(telegram_bot.contact_handler)(
                message_cooldown
            )

            async_to_sync(telegram_bot.contact_handler)(
                message_limit
            )

        self.assertEqual(otp_mock.await_count, 2)

        javob1 = message_cooldown.answer.await_args.args[0]
        javob2 = message_limit.answer.await_args.args[0]

        self.assertIn("35 soniya", javob1)
        self.assertIn("limiti tugadi", javob2)
        self.assertIn("240 soniya", javob2)

    def test_10_fallback_handler_yordam_xabarini_yuboradi(self):
        message = SimpleNamespace(
            answer=AsyncMock(),
        )

        async_to_sync(telegram_bot.fallback_handler)(message)

        message.answer.assert_awaited_once()

        matn = message.answer.await_args.args[0]
        kwargs = message.answer.await_args.kwargs

        self.assertIn("Raqamni yuborish", matn)
        self.assertIsNotNone(kwargs["reply_markup"])


class ZaxiraKanalTests(TestCase):
    def test_kanal_id_aytiladi(self):
        xabar = SimpleNamespace(chat=SimpleNamespace(type="channel", id=-1001234567890), answer=AsyncMock())
        async_to_sync(telegram_bot.kanal_id_handler)(xabar)
        matn = xabar.answer.call_args.args[0]
        self.assertIn("ZAXIRA_KANAL_ID=-1001234567890", matn)

    def test_kanal_postlari_tinglanadi(self):
        self.assertIn("channel_post", telegram_bot.dp.resolve_used_update_types())
