"""Bot orqali foydalanuvchilarga Telegram xabar yuborish.

Foydalanuvchining Telegram ID'si ro'yxatdan o'tishda bot orqali tasdiqlangan
telefon raqamidan olinadi (TelegramOTP). Xabar fon oqimida yuboriladi, shuning
uchun Telegram sekin javob bersa ham sayt kutib qolmaydi.
"""

import json
import logging
import threading
import urllib.request
from decimal import Decimal

from django.conf import settings

from .models import ObyektAzosi, TelegramOTP

logger = logging.getLogger("moliya.telegram")


def pul(qiymat):
    """5600000 -> "5.600.000" (xabarlarda nuqta bilan)."""
    return f"{abs(Decimal(qiymat)):,.0f}".replace(",", ".")


def telegram_id(foydalanuvchi):
    return (
        TelegramOTP.objects.filter(telefon=foydalanuvchi.username)
        .order_by("-yaratilgan_sana")
        .values_list("telegram_id", flat=True)
        .first()
    )


def _yubor(chat_id, matn):
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        return False
    sorov = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id": chat_id, "text": matn, "disable_web_page_preview": True}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(sorov, timeout=8) as javob:
            return json.loads(javob.read()).get("ok", False)
    except Exception as xato:  # bot bloklangan, internet yo'q va h.k.
        logger.warning("Telegram xabar yuborilmadi (chat %s): %s", chat_id, type(xato).__name__)
        return False


def fonda_ishlat(funksiya, *args):
    threading.Thread(target=funksiya, args=args, daemon=True).start()


def _hammaga(chat_idlar, matn):
    for chat_id in chat_idlar:
        _yubor(chat_id, matn)


def minus_klientlarga(obyekt, qoldiq, sabab, havola):
    """Hisob minusga tushganda obyektning klientlariga xabar yuboradi.

    Faqat "klient" rolidagi va qoldiqni ko'rish ruxsati bor a'zolarga boradi.
    Xabar olgan klientlar ismlari ro'yxatini qaytaradi.
    """
    azolar = ObyektAzosi.objects.filter(
        obyekt=obyekt, rol="klient", avans_korish=True
    ).select_related("foydalanuvchi")

    chat_idlar, ismlar = [], []
    for azo in azolar:
        chat_id = telegram_id(azo.foydalanuvchi)
        if chat_id:
            chat_idlar.append(chat_id)
            ismlar.append(azo.foydalanuvchi.first_name or azo.foydalanuvchi.username)

    if not chat_idlar:
        return []

    matn = (
        "🏗 BOBUR'S PROJECT\n"
        f"{obyekt.nomi}: hisob minusga tushdi.\n\n"
        f"Qoldiq: −{pul(qoldiq)} so‘m\n"
        f"{sabab}\n\n"
        f"Batafsil: {havola}"
    )
    fonda_ishlat(_hammaga, chat_idlar, matn)
    return ismlar
