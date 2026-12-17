import asyncio
import logging
import os
import sys
from pathlib import Path

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

import secrets
from datetime import timedelta
from math import ceil

import django
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup

BASE_DIR = Path(__file__).resolve().parent
sys.path.append(str(BASE_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings
from asgiref.sync import sync_to_async
from moliya.models import TelegramOTP

# Logging konfiguratsiyasi
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger("qurilish_hisob.bot")

# Telegram tokeni .env faylidan olinadi
BOT_TOKEN = settings.TELEGRAM_BOT_TOKEN


def telefon_tozalash(telefon: str) -> str:
    raqamlar = "".join(ch for ch in (telefon or "") if ch.isdigit())
    if len(raqamlar) == 9:
        raqamlar = "998" + raqamlar
    return raqamlar


@sync_to_async
def otp_yaratish(telefon: str, telegram_id: int):
    now = timezone.now()

    # Limitlar uchun vaqt oralig'i
    on_daqiqa_oldin = now - timedelta(minutes=10)
    bir_daqiqa_oldin = now - timedelta(seconds=60)

    # Oxirgi 10 daqiqadagi foydalanuvchi so'rovlari
    foydalanuvchi_sorovlari = TelegramOTP.objects.filter(
        telegram_id=telegram_id,
        yaratilgan_sana__gte=on_daqiqa_oldin
    ).order_by("yaratilgan_sana")

    # Oxirgi 10 daqiqadagi telefon raqam so'rovlari
    telefon_sorovlari = TelegramOTP.objects.filter(
        telefon=telefon,
        yaratilgan_sana__gte=on_daqiqa_oldin
    ).order_by("yaratilgan_sana")

    # 60 soniyalik qayta so'rash cheklovi
    oxirgi_sorov = TelegramOTP.objects.filter(
        Q(telegram_id=telegram_id) | Q(telefon=telefon)
    ).order_by("-yaratilgan_sana").first()

    if oxirgi_sorov and oxirgi_sorov.yaratilgan_sana > bir_daqiqa_oldin:
        kutish = ceil(
            (
                    oxirgi_sorov.yaratilgan_sana
                    + timedelta(seconds=60)
                    - now
            ).total_seconds()
        )

        return {
            "ok": False,
            "reason": "cooldown",
            "wait": max(1, kutish),
        }

    # 10 daqiqada 3 ta limitini tekshirish
    kutish_vaqtlar = []

    for sorovlar in (foydalanuvchi_sorovlari, telefon_sorovlari):
        vaqtlar = list(
            sorovlar.values_list("yaratilgan_sana", flat=True)
        )

        if len(vaqtlar) >= 3:
            keyingi_mumkin_vaqt = (
                    vaqtlar[len(vaqtlar) - 3]
                    + timedelta(minutes=10)
            )

            kutish = ceil(
                (keyingi_mumkin_vaqt - now).total_seconds()
            )

            kutish_vaqtlar.append(max(1, kutish))

    if kutish_vaqtlar:
        return {
            "ok": False,
            "reason": "limit",
            "wait": max(kutish_vaqtlar),
        }

    # Yangi OTP yaratish
    with transaction.atomic():
        kod = str(secrets.randbelow(900000) + 100000)

        # Avvalgi faol OTP kodlarini bekor qilish
        TelegramOTP.objects.filter(
            telefon=telefon,
            ishlatilgan=False
        ).update(ishlatilgan=True)

        # Yangi OTP kodini bazaga yozish
        TelegramOTP.objects.create(
            telefon=telefon,
            telegram_id=telegram_id,
            kod=kod,
            ishlatilgan=False,
        )

    return {
        "ok": True,
        "kod": kod,
    }


dp = Dispatcher()


@dp.message(CommandStart())
async def start_handler(message: Message):
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📱 Raqamni yuborish", request_contact=True)]
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )

    await message.answer(
        "Assalomu alaykum! <b>BOBUR'S PROJECT</b> tizimiga kirish yoki ro‘yxatdan o‘tish uchun "
        "pastdagi tugma orqali telefon raqamingizni yuboring:",
        reply_markup=kb,
        parse_mode="HTML",
    )


@dp.message(F.contact)
async def contact_handler(message: Message):
    # Faqat shaxsiy chatda ishlash
    if message.chat.type != "private":
        return

    if not message.from_user:
        return

    # Kontakt egasini tekshirish
    if (
            message.contact.user_id is None
            or message.contact.user_id != message.from_user.id
    ):
        await message.answer(
            "❌ Bu sizning telefon raqamingiz emas!\n\n"
            "Iltimos, faqat o'zingizning telefon raqamingizni yuboring."
        )
        return

    telefon = telefon_tozalash(message.contact.phone_number)

    if not telefon:
        await message.answer(
            "Telefon raqamni aniqlab bo‘lmadi. Qayta urinib ko‘ring."
        )
        return

    # OTP yaratish va limitlarni tekshirish
    natija = await otp_yaratish(telefon, message.from_user.id)

    # Limit ishlagan bo'lsa
    if not natija["ok"]:
        kutish = natija["wait"]

        if natija["reason"] == "cooldown":
            await message.answer(
                f"⏳ Yangi OTP olish uchun yana {kutish} soniya kuting."
            )
        else:
            await message.answer(
                f"🚫 OTP so‘rovlari limiti tugadi.\n\n"
                f"10 daqiqada ko‘pi bilan 3 ta kod olish mumkin.\n"
                f"{kutish} soniyadan keyin qayta urinib ko‘ring."
            )
        return

    kod = natija["kod"]

    await message.answer(
        f"✅ Raqam qabul qilindi: <code>+{telefon}</code>\n"
        f"🔐 Bir martalik OTP kodingiz: <code>{kod}</code>\n\n"
        f"Ushbu kodni saytdagi tasdiqlash maydoniga kiriting (5 daqiqa amal qiladi).",
        parse_mode="HTML",
    )


@dp.channel_post(F.text.in_({"/kanal_id", "/id"}))
async def kanal_id_handler(message: Message):
    """Zaxira kanalini sozlash: kanalga /kanal_id yozilsa, bot kanal ID'sini aytadi."""
    if message.chat.type != "channel":
        return
    await message.answer(
        f"Kanal ID: <code>{message.chat.id}</code>\n\n"
        "Serverdagi .env fayliga shu qatorni qo‘shing:\n"
        f"<code>ZAXIRA_KANAL_ID={message.chat.id}</code>",
        parse_mode="HTML",
    )


@dp.message()
async def fallback_handler(message: Message):
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📱 Raqamni yuborish", request_contact=True)]
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )

    await message.answer(
        "Kod olish uchun «📱 Raqamni yuborish» tugmasini bosing.",
        reply_markup=kb,
    )


async def main():
    if not BOT_TOKEN:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN topilmadi! .env faylini tekshiring."
        )

    bot = Bot(token=BOT_TOKEN)

    logger.info("Qurilish Hisob Telegram bot ishga tushmoqda.")

    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
