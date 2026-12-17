"""Dollar kursi: O‘zbekiston Markaziy banki (cbu.uz) rasmiy kursi.

Kurs keshda 3 soat saqlanadi. Markaziy bank sayti javob bermasa, oxirgi
olingan kurs, u ham bo‘lmasa, oxirgi kiritilgan dollar avansining kursi ishlatiladi.
"""
import json
import logging
import urllib.request
from decimal import Decimal, InvalidOperation

from django.core.cache import cache

logger = logging.getLogger(__name__)

CBU_URL = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/USD/"
KESH_KALIT = "dollar_kursi_cbu"
OXIRGI_KALIT = "dollar_kursi_cbu_oxirgi"
KESH_MUDDAT = 3 * 60 * 60
XATO_MUDDAT = 10 * 60


def _cbu_dan_olish():
    so_rov = urllib.request.Request(CBU_URL, headers={"User-Agent": "qurilish-hisob/1.0"})
    with urllib.request.urlopen(so_rov, timeout=4) as javob:
        malumot = json.loads(javob.read().decode("utf-8"))
    yozuv = malumot[0] if isinstance(malumot, list) else malumot
    kurs = Decimal(str(yozuv["Rate"]).replace(",", "."))
    if kurs <= 0:
        raise ValueError("Kurs noto‘g‘ri")
    return {"kurs": str(kurs), "sana": yozuv.get("Date", ""), "manba": "Markaziy bank"}


def dollar_kursi():
    """{"kurs": Decimal, "sana": "18.12.2026", "manba": "..."} yoki None."""
    natija = cache.get(KESH_KALIT)
    if natija is None:
        try:
            natija = _cbu_dan_olish()
            cache.set(KESH_KALIT, natija, KESH_MUDDAT)
            cache.set(OXIRGI_KALIT, natija, None)
        except Exception as xato:  # tarmoq, JSON yoki format xatosi
            logger.warning("Dollar kursini olib bo‘lmadi: %s", xato)
            natija = cache.get(OXIRGI_KALIT) or False
            # Har so‘rovda sekin saytni qayta-qayta kutmaslik uchun
            cache.set(KESH_KALIT, natija, XATO_MUDDAT)

    if not natija:
        from .models import Avans

        oxirgi = Avans.objects.filter(valyuta="USD").order_by("-sana", "-id").first()
        if oxirgi is None:
            return None
        natija = {"kurs": str(oxirgi.kurs), "sana": oxirgi.sana.strftime("%d.%m.%Y"), "manba": "oxirgi avans"}

    try:
        return {**natija, "kurs": Decimal(natija["kurs"])}
    except (InvalidOperation, KeyError, TypeError):
        return None
