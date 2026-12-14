from decimal import Decimal
from django.conf import settings
import secrets
from urllib.parse import urlencode, urlsplit
from datetime import timedelta

from hashlib import sha256
from math import ceil

from django.core.cache import cache
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import Resolver404, resolve
from django.utils import timezone
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from .models import AmalLogi, Avans, Kategoriya, Obyekt, ObyektAzosi, TaklifHavolasi, Xarajat, TelegramOTP

User = get_user_model()


# ==================== YORDAMCHI FUNKSIYALAR ====================

def telefon_tozalash(telefon):
    raqamlar = "".join(ch for ch in (telefon or "") if ch.isdigit())
    if not raqamlar:
        return ""
    if len(raqamlar) == 9:
        raqamlar = "998" + raqamlar
    return raqamlar


# Login/ro'yxatdan keyin "next" sifatida qabul qilinmaydigan sahifalar
POST_ONLY_URL_NAMES = {"chiqish"}


def xavfsiz_next_url(request):
    next_url = (
            request.POST.get("next")
            or request.GET.get("next")
            or ""
    )

    if not url_has_allowed_host_and_scheme(
            next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
    ):
        return ""

    # Faqat POST qabul qiladigan sahifaga (masalan, /chiqish/) GET bilan
    # yo'naltirish 405 xatosini beradi, shuning uchun bunday "next" e'tiborsiz.
    try:
        if resolve(urlsplit(next_url).path).url_name in POST_ONLY_URL_NAMES:
            return ""
    except Resolver404:
        pass

    return next_url


def mijoz_ip(request):
    """Mijoz IP manzili. Nginx orqasida X-Real-IP (nginx o'zi o'rnatadi) ishlatiladi."""
    if getattr(settings, "TRUST_PROXY_HEADERS", False):
        real_ip = request.META.get("HTTP_X_REAL_IP", "").strip()
        if real_ip:
            return real_ip
    return request.META.get("REMOTE_ADDR", "")


def xavfsiz_referer(request):
    referer = request.META.get("HTTP_REFERER", "")

    if url_has_allowed_host_and_scheme(
            referer,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
    ):
        return referer

    return ""


def otp_cache_key(prefix, value):
    digest = sha256(value.encode("utf-8")).hexdigest()
    return f"otp:{prefix}:{digest}"


def otp_cache_increment(key, timeout=600):
    cache.add(key, 0, timeout=timeout)

    try:
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=timeout)
        return 1


def foydalanuvchi_obyektlari(user):
    if not user.is_authenticated:
        return Obyekt.objects.none()
    if user.is_superuser:
        return Obyekt.objects.all().order_by("-yaratilgan_sana", "-id")
    obyekt_ids = (
        Obyekt.objects.filter(Q(ega=user) | Q(azolar__foydalanuvchi=user))
        .values_list("id", flat=True)
        .distinct()
    )
    return Obyekt.objects.filter(id__in=obyekt_ids).order_by("-yaratilgan_sana", "-id")


def get_obyekt_va_ruxsat(user, obyekt_id):
    obyekt = get_object_or_404(Obyekt, pk=obyekt_id)
    if user.is_superuser or obyekt.ega_id == user.id:
        return obyekt, {
            "egami": True,
            "rol": "egasi",
            "xarajat_korish": True,
            "avans_korish": True,
            "xarajat_qoshish": True,
            "avans_qoshish": True,
            "tahrirlash": True,
            "excel_yuklash": True,
        }

    azo = ObyektAzosi.objects.filter(obyekt=obyekt, foydalanuvchi=user).first()
    if not azo:
        raise PermissionDenied("Sizda bu obyektga kirish ruxsati yo‘q.")

    return obyekt, {
        "egami": False,
        "rol": azo.rol,
        "xarajat_korish": azo.xarajat_korish,
        "avans_korish": azo.avans_korish,
        "xarajat_qoshish": azo.xarajat_qoshish,
        "avans_qoshish": azo.avans_qoshish,
        "tahrirlash": azo.tahrirlash,
        "excel_yuklash": azo.excel_yuklash,
    }


def log_yoz(obyekt, user, amal_turi, tavsilot):
    foydalanuvchi = user if getattr(user, "is_authenticated", False) else None
    AmalLogi.objects.create(
        obyekt=obyekt,
        foydalanuvchi=foydalanuvchi,
        amal_turi=amal_turi,
        tavsilot=tavsilot,
    )


def _taklif_token_qollash(request, token):
    if not token:
        return None

    with transaction.atomic():
        try:
            taklif = (
                TaklifHavolasi.objects
                .select_for_update()
                .get(token=token)
            )
        except TaklifHavolasi.DoesNotExist:
            messages.error(request, "Taklif havolasi topilmadi.")
            return None

        # Token hali yaroqliligini qayta tekshirish
        if not taklif.yaroqlimi:
            messages.error(
                request,
                "Taklif havolasi eskirgan yoki allaqachon ishlatilgan."
            )
            return None

        obyekt = taklif.obyekt

        if obyekt.ega_id == request.user.id:
            taklif.ishlatilgan = True
            taklif.save(update_fields=["ishlatilgan"])

            messages.info(request, "Siz bu obyektning egasisiz.")
            return obyekt.id

        ruxsatlar = ObyektAzosi.standart_ruxsatlar(taklif.rol)

        azo, yaratildi = ObyektAzosi.objects.get_or_create(
            obyekt=obyekt,
            foydalanuvchi=request.user,
            defaults={
                "rol": taklif.rol,
                **ruxsatlar,
            },
        )

        # Taklifni ishlatilgan deb belgilash
        taklif.ishlatilgan = True
        taklif.save(update_fields=["ishlatilgan"])

        if yaratildi:
            messages.success(
                request,
                f"«{obyekt.nomi}» obyektiga "
                f"{taklif.get_rol_display()} sifatida qo‘shildingiz."
            )
        else:
            messages.info(
                request,
                "Siz allaqachon bu obyekt a’zosisiz. Taklif havolasi ishlatildi."
            )

        return obyekt.id


# ==================== AUTH (LOGIN / REGISTER / LOGOUT) ====================

def kirish_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    next_url = xavfsiz_next_url(request)
    if request.method == "POST":
        telefon = telefon_tozalash(request.POST.get("telefon"))
        parol = request.POST.get("parol", "")
        user = authenticate(request, username=telefon, password=parol)
        if user is not None:
            login(request, user)
            if next_url:
                return redirect(next_url)

            return redirect("dashboard")
        messages.error(request, "Telefon raqam yoki parol noto‘g‘ri.")

    return render(request, "moliya/login.html", {"next": next_url})


def royxatdan_otish_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    next_url = xavfsiz_next_url(request)

    if request.method == "POST":
        ism = request.POST.get("ism", "").strip()
        telefon = telefon_tozalash(request.POST.get("telefon"))
        otp_kod = request.POST.get("otp_kod", "").strip()
        parol = request.POST.get("parol", "")
        parol2 = request.POST.get("parol2", "")

        if not ism or not telefon or not otp_kod or not parol:
            messages.error(request, "Barcha maydonlarni to‘ldiring.")

        elif len(telefon) < 9:
            messages.error(request, "Telefon raqamni to‘g‘ri kiriting.")

        elif len(parol) < 6:
            messages.error(request, "Parol kamida 6 ta belgidan iborat bo‘lishi kerak.")

        elif parol != parol2:
            messages.error(request, "Parollar bir-biriga mos kelmadi.")

        elif User.objects.filter(username=telefon).exists():
            messages.error(request, "Bu telefon raqam allaqachon ro‘yxatdan o‘tgan.")

        else:
            ip_address = mijoz_ip(request)

            otp_natija = otp_tekshir_va_tasdiqla(
                telefon,
                otp_kod,
                ip_address,
            )

            if otp_natija["status"] == "blocked":
                kutish = otp_natija["wait"]

                messages.error(
                    request,
                    f"Juda ko‘p noto‘g‘ri urinish! "
                    f"{kutish} soniyadan keyin qayta urinib ko‘ring."
                )

            elif otp_natija["status"] != "ok":
                messages.error(
                    request,
                    "Telegram OTP kodi noto‘g‘ri yoki muddati o‘tgan (5 daqiqa)."
                )

            else:
                try:
                    user = User.objects.create_user(
                        username=telefon,
                        password=parol,
                        first_name=ism,
                    )

                except IntegrityError:
                    messages.error(
                        request,
                        "Bu telefon raqam allaqachon ro‘yxatdan o‘tgan."
                    )


                else:

                    login(request, user)

                    if next_url:
                        return redirect(next_url)

                    return redirect("dashboard")

    return render(
        request,
        "moliya/register.html",
        {"next": next_url, "bot_url": f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}"},
    )


# login_required yo'q: tizimdan allaqachon chiqqan foydalanuvchi "Chiqish"ni
# bossa, /kirish/?next=/chiqish/ ga emas, oddiy /kirish/ ga qaytariladi.
@require_POST
def chiqish_view(request):
    logout(request)
    return redirect("kirish")


@login_required
def taklif_qabul_qilish(request, token):
    taklif = (
        TaklifHavolasi.objects
        .select_related("obyekt")
        .filter(token=token)
        .first()
    )

    if not taklif:
        messages.error(request, "Taklif havolasi topilmadi.")
        return redirect("dashboard")

    if not taklif.yaroqlimi:
        messages.error(
            request,
            "Taklif havolasi eskirgan yoki allaqachon ishlatilgan."
        )
        return redirect("dashboard")

    # Faqat POST orqali taklifni qabul qilish
    if request.method == "POST":
        obyekt_id = _taklif_token_qollash(request, token)

        if obyekt_id:
            return redirect("obyekt_detail", pk=obyekt_id)

        return redirect("dashboard")

    # GET so‘rovida faqat tasdiqlash sahifasi ko‘rsatiladi
    return render(
        request,
        "moliya/taklif_tasdiqlash.html",
        {"taklif": taklif}
    )


# ==================== ASOSIY SAHIFALAR ====================
@login_required
def dashboard(request):
    holat = request.GET.get("holat", "barchasi")

    barcha_obyektlar = foydalanuvchi_obyektlari(request.user)
    barchasi_soni = barcha_obyektlar.count()
    faol_soni = barcha_obyektlar.filter(faolmi=True).count()
    tugagan_soni = barcha_obyektlar.filter(faolmi=False).count()

    if holat == "faol":
        obyektlar = barcha_obyektlar.filter(faolmi=True)
    elif holat == "tugagan":
        obyektlar = barcha_obyektlar.filter(faolmi=False)
    else:
        obyektlar = barcha_obyektlar

    azoliklar = {
        a.obyekt_id: a
        for a in ObyektAzosi.objects.filter(foydalanuvchi=request.user, obyekt__in=obyektlar)
    }
    obyekt_royxat = []
    for ob in obyektlar:
        egami = ob.ega_id == request.user.id or request.user.is_superuser
        azo = azoliklar.get(ob.id)
        avans_korish = egami or (azo and azo.avans_korish)
        rol_nomi = "Egasi" if egami else (azo.get_rol_display() if azo else "A’zo")
        oxirgi_xarajat = ob.xarajatlar.order_by("-sana", "-id").first()
        obyekt_royxat.append({
            "obyekt": ob,
            "avans_korish": avans_korish,
            "rol_nomi": rol_nomi,
            "oxirgi_xarajat": oxirgi_xarajat,
        })

    context = {
        "holat": holat,
        "obyekt_royxat": obyekt_royxat,
        "barchasi_soni": barchasi_soni,
        "faol_soni": faol_soni,
        "tugagan_soni": tugagan_soni,
    }
    return render(request, "moliya/dashboard.html", context)


@login_required
def obyekt_detail(request, pk):
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, pk)

    xarajatlar = obyekt.xarajatlar.select_related("kategoriya", "kiritgan_xodim").order_by("-sana", "-id")
    avanslar = obyekt.avanslar.select_related("kiritgan_xodim").order_by("-sana", "-id")
    loglar = obyekt.loglar.select_related("foydalanuvchi")[:50]
    azolar = obyekt.azolar.select_related("foydalanuvchi").order_by("id")
    faol_takliflar = [t for t in obyekt.takliflar.order_by("-yaratilgan_sana")[:10] if t.yaroqlimi]

    context = {
        "obyekt": obyekt,
        "ruxsat": ruxsat,
        "xarajatlar": xarajatlar,
        "avanslar": avanslar,
        "loglar": loglar,
        "azolar": azolar,
        "faol_takliflar": faol_takliflar,
        "rol_tanlovi": ObyektAzosi.ROL_TANLOVI,
        "kategoriyalar": Kategoriya.objects.filter(Q(ega=request.user) | Q(ega__isnull=True)),
        "birliklar": Xarajat.BIRLIK_TANLOVI,
        "bugun": timezone.localdate().isoformat(),
    }
    return render(request, "moliya/obyekt_detail.html", context)


@login_required
def obyekt_ochirish(request, pk):
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, pk)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi obyektni o‘chira oladi.")

    if request.method == "POST":
        nomi = obyekt.nomi
        obyekt.delete()
        messages.success(request, f"«{nomi}» obyekti butunlay o‘chirildi.")
        return redirect("dashboard")

    return redirect("obyekt_detail", pk=obyekt.id)


# ==================== OBYEKT VA A'ZOLAR BOSHQARUVI ====================

@login_required
def obyekt_qoshish(request):
    if request.method == "POST":
        nomi = request.POST.get("nomi", "").strip()
        if nomi:
            obyekt = Obyekt.objects.create(nomi=nomi, ega=request.user)
            ObyektAzosi.objects.get_or_create(
                obyekt=obyekt,
                foydalanuvchi=request.user,
                defaults={
                    "rol": "egasi",
                    "xarajat_korish": True,
                    "avans_korish": True,
                    "xarajat_qoshish": True,
                    "avans_qoshish": True,
                    "tahrirlash": True,
                    "excel_yuklash": True,
                },
            )
            messages.success(request, f"«{nomi}» obyekti yaratildi.")
    return redirect("dashboard")


@login_required
def obyekt_holat_ozgartir(request, pk):
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, pk)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi holatni o‘zgartira oladi.")
    if request.method == "POST":
        obyekt.faolmi = not obyekt.faolmi
        obyekt.save(update_fields=["faolmi"])
    return redirect("obyekt_detail", pk=obyekt.id)


@login_required
def azo_qoshish(request, obyekt_id):
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, obyekt_id)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi a’zo qo‘sha oladi.")

    if request.method == "POST":
        telefon = telefon_tozalash(request.POST.get("telefon"))
        rol = request.POST.get("rol", "klient")
        if rol not in dict(ObyektAzosi.ROL_TANLOVI):
            rol = "klient"

        foydalanuvchi = User.objects.filter(username=telefon).first()
        if not foydalanuvchi:
            messages.error(
                request,
                "Bu telefon raqamli foydalanuvchi hali ro‘yxatdan o‘tmagan. Bir martalik taklif havolasi yuboring.",
            )
        elif foydalanuvchi.id == obyekt.ega_id:
            messages.error(request, "Bu foydalanuvchi allaqachon obyekt egasi.")
        else:
            ruxsatlar = ObyektAzosi.standart_ruxsatlar(rol)
            _, yaratildi = ObyektAzosi.objects.get_or_create(
                obyekt=obyekt,
                foydalanuvchi=foydalanuvchi,
                defaults={"rol": rol, **ruxsatlar},
            )

            if yaratildi:
                messages.success(
                    request,
                    f"{foydalanuvchi.first_name or foydalanuvchi.username} obyektga qo‘shildi."
                )
            else:
                messages.info(
                    request,
                    "Bu foydalanuvchi allaqachon obyekt a’zosi."
                )

    return redirect("obyekt_detail", pk=obyekt.id)


@login_required
def azo_ruxsat_ozgartir(request, azo_id):
    azo = get_object_or_404(ObyektAzosi, pk=azo_id)
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, azo.obyekt_id)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi ruxsatlarni o‘zgartira oladi.")

    if request.method == "POST" and azo.foydalanuvchi_id != obyekt.ega_id:
        azo.xarajat_korish = bool(request.POST.get("xarajat_korish"))
        azo.avans_korish = bool(request.POST.get("avans_korish"))
        azo.xarajat_qoshish = bool(request.POST.get("xarajat_qoshish"))
        azo.avans_qoshish = bool(request.POST.get("avans_qoshish"))
        azo.tahrirlash = bool(request.POST.get("tahrirlash"))
        azo.excel_yuklash = bool(request.POST.get("excel_yuklash"))
        azo.save()
        messages.success(request, f"{azo.foydalanuvchi.first_name or azo.foydalanuvchi.username} ruxsatlari saqlandi.")

    return redirect("obyekt_detail", pk=obyekt.id)


@login_required
def azo_ochirish(request, azo_id):
    azo = get_object_or_404(ObyektAzosi, pk=azo_id)
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, azo.obyekt_id)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi a’zoni o‘chira oladi.")

    if request.method == "POST" and azo.foydalanuvchi_id != obyekt.ega_id:
        azo.delete()
        messages.success(request, "A’zo obyekt tarkibidan chiqarildi.")

    return redirect("obyekt_detail", pk=obyekt.id)


@login_required
def taklif_yaratish(request, obyekt_id):
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, obyekt_id)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi taklif havolasi yarata oladi.")

    if request.method == "POST":
        rol = request.POST.get("rol", "klient")
        if rol not in dict(ObyektAzosi.ROL_TANLOVI):
            rol = "klient"
        TaklifHavolasi.objects.create(
            obyekt=obyekt,
            yaratgan=request.user,
            rol=rol,
            token=secrets.token_urlsafe(24),
        )
        messages.success(request, "Bir martalik taklif havolasi yaratildi.")

    return redirect("obyekt_detail", pk=obyekt.id)


# ==================== XARAJAT VA AVANS CRUD + LOGLAR ====================

@login_required
def xarajat_qoshish(request):
    if request.method == "POST":
        obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, request.POST.get("obyekt"))
        if not ruxsat["xarajat_qoshish"]:
            raise PermissionDenied("Sizda bu obyektga xarajat qo‘shish ruxsati yo‘q.")

        sana = request.POST.get("sana") or timezone.localdate()
        nomlar = request.POST.getlist("mahsulot_nomi[]")
        kategoriyalar = request.POST.getlist("kategoriya[]")
        miqdorlar = request.POST.getlist("miqdor[]")
        birliklar = request.POST.getlist("birlik[]")
        narxlar = request.POST.getlist("dona_narxi[]")

        for i in range(len(nomlar)):
            nomi = nomlar[i].strip()
            if not nomi:
                continue
            kat_id = kategoriyalar[i] if i < len(kategoriyalar) and kategoriyalar[i] else None
            miqdor = Decimal(miqdorlar[i] or "1") if i < len(miqdorlar) else Decimal("1")
            birlik = birliklar[i] if i < len(birliklar) and birliklar[i] else "dona"
            narx = Decimal(narxlar[i] or "0") if i < len(narxlar) else Decimal("0")

            x = Xarajat.objects.create(
                obyekt=obyekt,
                sana=sana,
                mahsulot_nomi=nomi,
                kategoriya_id=int(kat_id) if kat_id else None,
                miqdor=miqdor,
                birlik=birlik,
                dona_narxi=narx,
                kiritgan_xodim=request.user,
            )
            log_yoz(
                obyekt,
                request.user,
                "Xarajat qo‘shildi",
                f"«{x.mahsulot_nomi}» ({x.miqdor} {x.birlik} × {x.dona_narxi:,.0f}) = {x.jami_uzs:,.0f} so‘m".replace(
                    ",", " "),
            )

    return redirect(xavfsiz_referer(request) or "dashboard")


@login_required
def xarajat_tahrirlash(request, pk):
    xarajat = get_object_or_404(Xarajat, pk=pk)
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, xarajat.obyekt_id)
    if not ruxsat["tahrirlash"]:
        raise PermissionDenied("Sizda bu xarajatni tahrirlash ruxsati yo‘q.")

    if request.method == "POST":
        eski_jami = xarajat.jami_uzs
        eski_nom = xarajat.mahsulot_nomi

        sana = request.POST.get("sana")
        if sana:
            xarajat.sana = sana
        xarajat.mahsulot_nomi = request.POST.get("mahsulot_nomi",
                                                 xarajat.mahsulot_nomi).strip() or xarajat.mahsulot_nomi
        kat_id = request.POST.get("kategoriya")
        xarajat.kategoriya_id = int(kat_id) if kat_id else None
        xarajat.miqdor = Decimal(request.POST.get("miqdor") or xarajat.miqdor)
        xarajat.birlik = request.POST.get("birlik") or xarajat.birlik
        xarajat.dona_narxi = Decimal(request.POST.get("dona_narxi") or xarajat.dona_narxi)
        xarajat.izoh = request.POST.get("izoh", "").strip()
        xarajat.save()

        log_yoz(
            obyekt,
            request.user,
            "Xarajat o‘zgartirildi",
            f"«{eski_nom}» → «{xarajat.mahsulot_nomi}»: {eski_jami:,.0f} so‘m → {xarajat.jami_uzs:,.0f} so‘m".replace(
                ",", " "),
        )
        messages.success(request, "Xarajat o‘zgartirildi va logga yozildi.")

    return redirect("obyekt_detail", pk=obyekt.id)


@login_required
def xarajat_ochirish(request, pk):
    xarajat = get_object_or_404(Xarajat, pk=pk)
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, xarajat.obyekt_id)
    if not ruxsat["tahrirlash"]:
        raise PermissionDenied("Sizda bu xarajatni o‘chirish ruxsati yo‘q.")

    if request.method == "POST":
        nom = xarajat.mahsulot_nomi
        jami = xarajat.jami_uzs
        xarajat.delete()

        log_yoz(
            obyekt,
            request.user,
            "Xarajat o‘chirildi",
            f"«{nom}» ({jami:,.0f} so‘m) o‘chirildi".replace(",", " "),
        )
        messages.success(request, "Xarajat o‘chirildi va logga yozildi.")

    return redirect("obyekt_detail", pk=obyekt.id)


@login_required
def avans_qoshish(request):
    if request.method == "POST":
        obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, request.POST.get("obyekt"))
        if not ruxsat["avans_qoshish"]:
            raise PermissionDenied("Sizda bu obyektga avans qo‘shish ruxsati yo‘q.")

        valyuta = request.POST.get("valyuta", "UZS")
        kurs = Decimal(request.POST.get("kurs") or "1") if valyuta == "USD" else Decimal("1")
        summa = Decimal(request.POST.get("summa") or "0")
        izoh = request.POST.get("izoh", "").strip()

        avans = Avans.objects.create(
            obyekt=obyekt,
            sana=request.POST.get("sana") or timezone.localdate(),
            summa=summa,
            valyuta=valyuta,
            kurs=kurs,
            izoh=izoh,
            kiritgan_xodim=request.user,
        )
        log_yoz(
            obyekt,
            request.user,
            "Avans qo‘shildi",
            f"({avans.summa} {avans.valyuta}) {avans.summa_uzs:,.0f} so‘m qo‘shildi".replace(",", " "),
        )

    return redirect(xavfsiz_referer(request) or "dashboard")


@login_required
def avans_tahrirlash(request, pk):
    avans = get_object_or_404(Avans, pk=pk)
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, avans.obyekt_id)
    if not ruxsat["tahrirlash"]:
        raise PermissionDenied("Sizda bu avansni tahrirlash ruxsati yo‘q.")

    if request.method == "POST":
        eski_uzs = avans.summa_uzs
        eski_asl = f"{avans.summa} {avans.valyuta}"

        sana = request.POST.get("sana")
        if sana:
            avans.sana = sana

        summa_raw = request.POST.get("summa")
        if summa_raw not in (None, ""):
            avans.summa = Decimal(summa_raw)

        valyuta_raw = request.POST.get("valyuta")
        if valyuta_raw in ("UZS", "USD"):
            avans.valyuta = valyuta_raw

        kurs_raw = request.POST.get("kurs")
        if avans.valyuta == "USD":
            if kurs_raw not in (None, ""):
                avans.kurs = Decimal(kurs_raw)
        else:
            avans.kurs = Decimal("1")

        avans.izoh = request.POST.get("izoh", "").strip()
        avans.save()

        yangi_asl = f"{avans.summa} {avans.valyuta}"
        yangi_uzs = avans.summa_uzs

        log_yoz(
            obyekt,
            request.user,
            "Avans o‘zgartirildi",
            f"({eski_asl}) {eski_uzs:,.0f} so‘m → ({yangi_asl}) {yangi_uzs:,.0f} so‘m".replace(",", " "),
        )
        messages.success(request, "Avans o‘zgartirildi va logga yozildi.")

    return redirect("obyekt_detail", pk=obyekt.id)


@login_required
def avans_ochirish(request, pk):
    avans = get_object_or_404(Avans, pk=pk)
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, avans.obyekt_id)
    if not ruxsat["tahrirlash"]:
        raise PermissionDenied("Sizda bu avansni o‘chirish ruxsati yo‘q.")

    if request.method == "POST":
        asl = f"{avans.summa} {avans.valyuta}"
        uzs = avans.summa_uzs
        avans.delete()

        log_yoz(
            obyekt,
            request.user,
            "Avans o‘chirildi",
            f"({asl}) {uzs:,.0f} so‘m o‘chirildi".replace(",", " "),
        )
        messages.success(request, "Avans o‘chirildi va logga yozildi.")

    return redirect("obyekt_detail", pk=obyekt.id)


# ==================== PROFIL VA SOZLAMALAR ====================

@login_required
def profil(request):
    if request.method == "POST":
        amal = request.POST.get("amal")
        if amal == "ism":
            yangi_ism = request.POST.get("ism", "").strip()
            if yangi_ism:
                request.user.first_name = yangi_ism
                request.user.save()
                messages.success(request, "Ismingiz yangilandi.")
        elif amal == "parol":
            eski = request.POST.get("eski_parol", "")
            yangi = request.POST.get("yangi_parol", "")
            if not request.user.check_password(eski):
                messages.error(request, "Eski parol noto‘g‘ri.")
            elif len(yangi) < 6:
                messages.error(request, "Yangi parol kamida 6 ta belgi bo‘lishi kerak.")
            else:
                request.user.set_password(yangi)
                request.user.save()
                login(request, request.user)
                messages.success(request, "Parol muvaffaqiyatli o‘zgartirildi.")
        return redirect("profil")

    return render(request, "moliya/profil.html")


@login_required
def sozlamalar(request):
    if request.method == "POST":
        nomi = request.POST.get("nomi", "").strip()
        if nomi:
            Kategoriya.objects.get_or_create(ega=request.user, nomi=nomi)
            messages.success(request, f"«{nomi}» kategoriyasi qo‘shildi.")
        return redirect("sozlamalar")

    kategoriyalar = Kategoriya.objects.filter(ega=request.user)
    return render(request, "moliya/sozlamalar.html", {"kategoriyalar": kategoriyalar})


@login_required
def kategoriya_ochirish(request, pk):
    if request.method == "POST":
        kat = get_object_or_404(Kategoriya, pk=pk, ega=request.user)
        kat.delete()
        messages.success(request, "Kategoriya o‘chirildi.")
    return redirect("sozlamalar")


# ==================== EXCEL EXPORT ====================

@login_required
def excel_export(request, pk=None):
    wb = openpyxl.Workbook()
    ws = wb.active

    if pk:
        obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, pk)
        if not ruxsat["excel_yuklash"]:
            raise PermissionDenied("Sizda Excel yuklab olish ruxsati yo‘q.")
        obyektlar = [obyekt]
        avans_korsat = ruxsat["avans_korish"]
        fayl_nomi = f"{obyekt.nomi}_hisobot.xlsx"
        ws.title = "Hisobot"
        umumiy_rejimi = False
    else:
        obyektlar = list(
            foydalanuvchi_obyektlari(request.user)
            .filter(Q(ega=request.user) | Q(azolar__foydalanuvchi=request.user, azolar__excel_yuklash=True))
            .distinct()
        )
        avans_korsat = True
        fayl_nomi = "barcha_obyektlar_hisobot.xlsx"
        ws.title = "Umumiy hisobot"
        umumiy_rejimi = True

    header_font = Font(bold=True, color="FFFFFF")
    kirim_fill = PatternFill(start_color="065F46", end_color="065F46", fill_type="solid")
    chiqim_fill = PatternFill(start_color="7F1D1D", end_color="7F1D1D", fill_type="solid")
    obyekt_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    jami_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    bold_font = Font(bold=True)
    num_fmt = "#,##0"

    qator = 1
    umumiy_avans_jami = Decimal("0")
    umumiy_xarajat_jami = Decimal("0")

    def sarlavha_qator(matn, fill):
        nonlocal qator
        ws.merge_cells(start_row=qator, start_column=1, end_row=qator, end_column=8)
        cell = ws.cell(row=qator, column=1, value=matn)
        cell.font = header_font
        cell.fill = fill
        cell.alignment = Alignment(horizontal="left", vertical="center")
        qator += 1

    def ustun_sarlavhalari(ustunlar, fill):
        nonlocal qator
        for col_idx, nom in enumerate(ustunlar, start=1):
            cell = ws.cell(row=qator, column=col_idx, value=nom)
            cell.font = header_font
            cell.fill = fill
            cell.alignment = Alignment(horizontal="center")
        qator += 1

    for ob in obyektlar:
        if umumiy_rejimi:
            sarlavha_qator(f"OBYEKT: {ob.nomi}", obyekt_fill)

        ob_avans_sum = Decimal("0")
        ob_xarajat_sum = Decimal("0")

        if avans_korsat:
            sarlavha_qator("KIRIM (AVANSLAR)", kirim_fill)
            ustun_sarlavhalari(
                ["Sana", "Valyuta", "Kurs", "Asl summa", "Izoh / O‘zgarish", "Kiritgan", "", "Summa (so‘m)"],
                kirim_fill,
            )

            avans_loglari = list(
                ob.loglar.filter(amal_turi__icontains="Avans").order_by("yaratilgan_sana", "id")
            )

            for a in ob.avanslar.select_related("kiritgan_xodim").order_by("sana", "id"):
                ob_avans_sum += a.summa_uzs
                ws.append([
                    a.sana.strftime("%d.%m.%Y"),
                    a.valyuta,
                    float(a.kurs),
                    float(a.summa),
                    a.izoh or "-",
                    a.kiritgan_xodim.first_name or a.kiritgan_xodim.username if a.kiritgan_xodim else "-",
                    "",
                    float(a.summa_uzs),
                ])
                ws.cell(row=qator, column=4).number_format = "#,##0.00"
                ws.cell(row=qator, column=8).number_format = num_fmt
                qator += 1

            for lg in avans_loglari:
                if "o‘zgartirildi" in lg.amal_turi.lower() or "o‘chirildi" in lg.amal_turi.lower():
                    ws.append([
                        lg.yaratilgan_sana.strftime("%d.%m.%Y"),
                        "LOG",
                        "",
                        "",
                        f"{lg.amal_turi}: {lg.tavsilot}",
                        lg.foydalanuvchi.first_name or lg.foydalanuvchi.username if lg.foydalanuvchi else "-",
                        "",
                        "",
                    ])
                    ws.cell(row=qator, column=5).font = Font(italic=True, color="B45309")
                    qator += 1

            ws.append(["", "", "", "", "JAMI KIRIM (AVANS):", "", "", float(ob_avans_sum)])
            ws.cell(row=qator, column=5).font = bold_font
            ws.cell(row=qator, column=8).font = bold_font
            ws.cell(row=qator, column=8).number_format = num_fmt
            qator += 2

        sarlavha_qator("CHIQIM (XARAJATLAR)", chiqim_fill)
        ustun_sarlavhalari(
            ["Sana", "Kategoriya", "Mahsulot / Xizmat", "Miqdor", "Birlik", "Narxi (so‘m)", "Kiritgan", "Jami (so‘m)"],
            chiqim_fill,
        )

        for x in ob.xarajatlar.select_related("kategoriya", "kiritgan_xodim").order_by("sana", "id"):
            qator_jami = x.miqdor * x.dona_narxi
            ob_xarajat_sum += qator_jami
            ws.append([
                x.sana.strftime("%d.%m.%Y"),
                x.kategoriya.nomi if x.kategoriya else "-",
                x.mahsulot_nomi,
                float(x.miqdor),
                x.birlik,
                float(x.dona_narxi),
                x.kiritgan_xodim.first_name or x.kiritgan_xodim.username if x.kiritgan_xodim else "-",
                float(qator_jami),
            ])
            ws.cell(row=qator, column=6).number_format = num_fmt
            ws.cell(row=qator, column=8).number_format = num_fmt
            qator += 1

        ws.append(["", "", "JAMI CHIQIM (XARAJAT):", "", "", "", "", float(ob_xarajat_sum)])
        ws.cell(row=qator, column=3).font = bold_font
        ws.cell(row=qator, column=8).font = bold_font
        ws.cell(row=qator, column=8).number_format = num_fmt
        qator += 1

        if avans_korsat:
            qoldiq = ob_avans_sum - ob_xarajat_sum
            holat_nomi = "QOLDIQ:" if qoldiq >= 0 else "YETMADI:"

            ws.append(["", "", "JAMI AVANS:", "", "", "", "", float(ob_avans_sum)])
            ws.cell(row=qator, column=3).font = bold_font
            ws.cell(row=qator, column=8).font = bold_font
            ws.cell(row=qator, column=8).number_format = num_fmt
            qator += 1

            ws.append(["", "", "JAMI CHIQIM:", "", "", "", "", float(ob_xarajat_sum)])
            ws.cell(row=qator, column=3).font = bold_font
            ws.cell(row=qator, column=8).font = bold_font
            ws.cell(row=qator, column=8).number_format = num_fmt
            qator += 1

            ws.append(["", "", holat_nomi, "", "", "", "", float(qoldiq)])
            ws.cell(row=qator, column=3).font = bold_font
            ws.cell(row=qator, column=8).font = Font(bold=True, color="047857" if qoldiq >= 0 else "B91C1C")
            ws.cell(row=qator, column=8).number_format = num_fmt
            qator += 2

            umumiy_avans_jami += ob_avans_sum

        umumiy_xarajat_jami += ob_xarajat_sum
        qator += 1

    if umumiy_rejimi:
        sarlavha_qator("BARCHA OBYEKTLAR BO‘YICHA UMUMIY JAMI", jami_fill)
        umumiy_qoldiq = umumiy_avans_jami - umumiy_xarajat_jami
        umumiy_holat = "UMUMIY QOLDIQ:" if umumiy_qoldiq >= 0 else "UMUMIY YETMADI:"

        ws.append(["", "", "UMUMIY AVANS:", "", "", "", "", float(umumiy_avans_jami)])
        ws.cell(row=qator, column=3).font = bold_font
        ws.cell(row=qator, column=8).font = bold_font
        ws.cell(row=qator, column=8).number_format = num_fmt
        qator += 1

        ws.append(["", "", "UMUMIY CHIQIM:", "", "", "", "", float(umumiy_xarajat_jami)])
        ws.cell(row=qator, column=3).font = bold_font
        ws.cell(row=qator, column=8).font = bold_font
        ws.cell(row=qator, column=8).number_format = num_fmt
        qator += 1

        ws.append(["", "", umumiy_holat, "", "", "", "", float(umumiy_qoldiq)])
        ws.cell(row=qator, column=3).font = bold_font
        ws.cell(row=qator, column=8).font = Font(bold=True, color="047857" if umumiy_qoldiq >= 0 else "B91C1C")
        ws.cell(row=qator, column=8).number_format = num_fmt

    kengliklar = [13, 18, 28, 12, 12, 16, 18, 20]
    for i, w in enumerate(kengliklar, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="{fayl_nomi}"'
    wb.save(response)
    return response


def otp_tekshir_va_tasdiqla(
        telefon: str,
        kod: str,
        ip_address: str
):
    kod = (kod or "").strip()
    telefon = telefon_tozalash(telefon)

    if not telefon or not kod:
        return {"status": "invalid"}

    ip_address = ip_address or "unknown"

    # Limitlar
    WINDOW = 600
    LOCK_TIME = 600
    PHONE_LIMIT = 5
    IP_LIMIT = 20

    # Telefon + IP uchun alohida kalit
    phone_ip = f"{telefon}:{ip_address}"

    phone_key = otp_cache_key("fail:phone", phone_ip)
    ip_key = otp_cache_key("fail:ip", ip_address)

    phone_lock = otp_cache_key("lock:phone", phone_ip)
    ip_lock = otp_cache_key("lock:ip", ip_address)

    now = timezone.now()
    now_timestamp = now.timestamp()

    # Bloklangan holatni tekshirish
    lock_times = []

    for lock_key in (phone_lock, ip_lock):
        blocked_until = cache.get(lock_key)

        if blocked_until:
            remaining = ceil(blocked_until - now_timestamp)

            if remaining > 0:
                lock_times.append(remaining)
            else:
                cache.delete(lock_key)

    if lock_times:
        return {
            "status": "blocked",
            "wait": max(lock_times),
        }

    # OTP ning 5 daqiqalik amal qilish muddati
    chegara = now - timedelta(minutes=5)

    otp = (
        TelegramOTP.objects.filter(
            telefon=telefon,
            kod=kod,
            ishlatilgan=False,
            yaratilgan_sana__gte=chegara,
        )
        .order_by("-yaratilgan_sana", "-id")
        .first()
    )

    # OTP noto'g'ri yoki muddati o'tgan
    if not otp:
        phone_attempts = otp_cache_increment(
            phone_key, WINDOW
        )

        ip_attempts = otp_cache_increment(
            ip_key, WINDOW
        )

        # Telefon + IP limitiga yetildi
        if phone_attempts >= PHONE_LIMIT:
            cache.set(
                phone_lock,
                now_timestamp + LOCK_TIME,
                timeout=LOCK_TIME,
            )

        # IP limitiga yetildi
        if ip_attempts >= IP_LIMIT:
            cache.set(
                ip_lock,
                now_timestamp + LOCK_TIME,
                timeout=LOCK_TIME,
            )

        if phone_attempts >= PHONE_LIMIT or ip_attempts >= IP_LIMIT:
            return {
                "status": "blocked",
                "wait": LOCK_TIME,
            }

        return {"status": "invalid"}

    # OTP muvaffaqiyatli tasdiqlandi
    otp.ishlatilgan = True
    otp.save(update_fields=["ishlatilgan"])

    # Telefon + IP xato hisoblagichlarini tozalash
    cache.delete(phone_key)
    cache.delete(phone_lock)

    return {"status": "ok"}
