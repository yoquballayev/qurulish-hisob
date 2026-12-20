from decimal import Decimal
from django.conf import settings
import re
import secrets
from urllib.parse import quote, urlencode, urlsplit
from datetime import date, timedelta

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
from django.db.models import Count, Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import Resolver404, resolve, reverse
from django.utils import timezone
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from .kurs import dollar_kursi
from . import telegram_xabar
from .models import (
    AmalLogi, Avans, HisobDavri, Kategoriya, Obyekt, ObyektAzosi, TaklifHavolasi, TelegramOTP, Xarajat,
)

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


def joriy_qoldiq(obyekt):
    return obyekt.joriy_davr().qoldiq


def minus_tekshir(request, obyekt, oldingi_qoldiq, sabab):
    """Qoldiq 0 dan yuqori bo'lib, endi minusga tushgan bo'lsa, klientlarga Telegram xabar."""
    if oldingi_qoldiq < 0:
        return
    qoldiq = joriy_qoldiq(obyekt)
    if qoldiq >= 0:
        return
    havola = request.build_absolute_uri(reverse("obyekt_detail", args=[obyekt.id]))
    ismlar = telegram_xabar.minus_klientlarga(obyekt, qoldiq, sabab, havola)
    if ismlar:
        log_yoz(
            obyekt, request.user, "Klientga xabar",
            f"Hisob minusga tushdi — {son(qoldiq)} so‘m. Telegram xabar yuborildi: {', '.join(ismlar)}",
        )
        messages.info(request, f"Hisob minusga tushdi. Klientga Telegram xabar yuborildi: {', '.join(ismlar)}.")


def raqam(qiymat, standart="0"):
    """Formadagi sonni o'qish: "1.000.000" -> 1000000, "2,5" -> 2.5, "1 250 000" -> 1250000.

    Saytda minglik nuqta (.) bilan, kasr esa vergul (,) bilan yoziladi.
    """
    s = str(qiymat if qiymat not in (None, "") else standart).strip()
    s = s.replace(" ", "").replace("\u00a0", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    return Decimal(s)


def davr_nomi(davr):
    """"Yanvar" -> "Yanvar davri", nomsiz bo'lsa "2-davr"."""
    return f"{davr.nomi} davri" if davr.nomi else davr.sarlavha


def son(qiymat):
    """Pul va miqdorni o'qishga qulay ko'rinishda: 1250000.00 -> "1 250 000", 2.50 -> "2,5"."""
    if qiymat is None:
        return "0"
    qiymat = Decimal(qiymat)
    if qiymat == qiymat.to_integral_value():
        return f"{qiymat:,.0f}".replace(",", " ")
    butun, kasr = f"{qiymat:,.2f}".split(".")
    kasr = kasr.rstrip("0")
    return f"{butun.replace(',', ' ')},{kasr}"


def avans_matn(avans):
    if avans.valyuta == "USD":
        return f"{son(avans.summa)} $ (kurs {son(avans.kurs)}) = {son(avans.summa_uzs)} so‘m"
    return f"{son(avans.summa_uzs)} so‘m"


def obyekt_url(obyekt_id, modal=None):
    """Obyekt sahifasi manzili; modal berilsa, sahifa ochilganda o'sha oyna ham ochiladi."""
    url = reverse("obyekt_detail", args=[obyekt_id])
    return f"{url}?{urlencode({'modal': modal})}" if modal else url


def fetch_sorovmi(request):
    return request.headers.get("X-Requested-With") == "fetch"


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
                f"{obyekt.nomi} obyektiga "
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
    royxatdan_otish_mumkin = royxatdan_otish_ruxsatmi(next_url)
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

    return render(
        request,
        "moliya/login.html",
        {"next": next_url, "royxatdan_otish_mumkin": royxatdan_otish_mumkin},
    )


def taklif_havolasi_bilanmi(next_url):
    """next manzili yaroqli taklif havolasi (/join/<token>/) bo'lsa True."""
    if not next_url:
        return False
    try:
        mos = resolve(urlsplit(next_url).path)
    except Resolver404:
        return False
    if mos.url_name != "taklif_qabul_qilish":
        return False
    taklif = TaklifHavolasi.objects.filter(token=mos.kwargs.get("token", "")).first()
    return bool(taklif and taklif.yaroqlimi)


def royxatdan_otish_ruxsatmi(next_url):
    return settings.ROYXATDAN_OTISH_OCHIQ or taklif_havolasi_bilanmi(next_url)


def royxatdan_otish_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    next_url = xavfsiz_next_url(request)

    if not royxatdan_otish_ruxsatmi(next_url):
        if request.method == "POST":
            messages.error(request, "Ro‘yxatdan o‘tish faqat taklif havolasi orqali mumkin.")
        return render(request, "moliya/register_yopiq.html", {"next": next_url}, status=403)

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
        davr = ob.joriy_davr()
        oxirgi_xarajat = davr.xarajatlar.order_by("-sana", "-id").first()
        jami_xarajat = davr.jami_xarajat
        obyekt_royxat.append({
            "obyekt": ob,
            "davr": davr,
            "jami_xarajat": jami_xarajat,
            "qoldiq": davr.jami_avans - jami_xarajat,
            "avans_korish": avans_korish,
            "rol_nomi": rol_nomi,
            "oxirgi_xarajat": oxirgi_xarajat,
        })

    bugun = timezone.localdate()
    oy_boshi = bugun.replace(day=1)
    otgan_oy_oxiri = oy_boshi - timedelta(days=1)
    context = {
        "hisobot_davrlari": {
            "bu_oy": (oy_boshi.isoformat(), bugun.isoformat()),
            "otgan_oy": (otgan_oy_oxiri.replace(day=1).isoformat(), otgan_oy_oxiri.isoformat()),
            "bu_yil": (bugun.replace(month=1, day=1).isoformat(), bugun.isoformat()),
        },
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

    joriy_davr = obyekt.joriy_davr()
    davrlar = list(obyekt.davrlar.order_by("-raqam"))
    davr_param = request.GET.get("davr", "")

    if davr_param == "hammasi":
        tanlangan_davr = None
        xarajat_qs = obyekt.xarajatlar.all()
        avans_qs = obyekt.avanslar.all()
        jami = {"avans": obyekt.jami_avans, "xarajat": obyekt.jami_xarajat}
    else:
        tanlangan_davr = next((d for d in davrlar if str(d.id) == davr_param), joriy_davr)
        xarajat_qs = tanlangan_davr.xarajatlar.all()
        avans_qs = tanlangan_davr.avanslar.all()
        jami = {"avans": tanlangan_davr.jami_avans, "xarajat": tanlangan_davr.jami_xarajat}
    jami["qoldiq"] = jami["avans"] - jami["xarajat"]

    xarajatlar = xarajat_qs.select_related("kategoriya", "kiritgan_xodim").order_by("-sana", "-id")
    # Usta haqlari: kimga qancha to'langan (tanlangan davr / butun loyiha)
    ustalar = list(
        xarajat_qs.exclude(usta="").values("usta")
        .annotate(jami=Sum("jami_uzs"), soni=Count("id")).order_by("-jami")
    )
    usta_nomlari = sorted(set(obyekt.xarajatlar.exclude(usta="").values_list("usta", flat=True)))
    avanslar = avans_qs.select_related("kiritgan_xodim").order_by("-sana", "-id")
    loglar = list(obyekt.loglar.select_related("foydalanuvchi")[:100])
    for lg in loglar:
        lg.kun = timezone.localtime(lg.yaratilgan_sana).date()
    azolar = obyekt.azolar.select_related("foydalanuvchi").order_by("id")
    faol_takliflar = [t for t in obyekt.takliflar.order_by("-yaratilgan_sana")[:10] if t.yaroqlimi]

    context = {
        "obyekt": obyekt,
        "ruxsat": ruxsat,
        "joriy_davr": joriy_davr,
        "davrlar": davrlar,
        "tanlangan_davr": tanlangan_davr,
        "hammasi_rejimi": tanlangan_davr is None,
        "yozish_mumkin": tanlangan_davr is not None and tanlangan_davr.ochiqmi,
        "jami": jami,
        "kayfiyat": kayfiyat(jami["qoldiq"]),
        "ochiq_modal": request.GET.get("modal", ""),
        "xarajatlar": xarajatlar,
        "avanslar": avanslar,
        "loglar": loglar,
        "azolar": azolar,
        "faol_takliflar": faol_takliflar,
        "ustalar": ustalar,
        "ustalar_jami": sum((u["jami"] for u in ustalar), Decimal("0")),
        "usta_nomlari": usta_nomlari,
        "rol_tanlovi": ObyektAzosi.ROL_TANLOVI,
        "kategoriyalar": Kategoriya.objects.filter(Q(ega=request.user) | Q(ega__isnull=True)),
        "birliklar": Xarajat.BIRLIK_TANLOVI,
        "bugun": timezone.localdate().isoformat(),
    }
    return render(request, "moliya/obyekt_detail.html", context)


def kayfiyat(qoldiq):
    """Qoldiqqa qarab stiker: foyda - kulgan, nol - xotirjam, zarar - yig'lagan."""
    if qoldiq > 0:
        return {"kod": "1f604", "belgi": "😄", "matn": "Foydada", "rang": "pos"}
    if qoldiq == 0:
        return {"kod": "1f60c", "belgi": "😌", "matn": "Nolda", "rang": "muted"}
    return {"kod": "1f62d", "belgi": "😭", "matn": "Zararda", "rang": "neg"}


@login_required
@require_POST
def davr_yopish(request, pk):
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, pk)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi hisob davrini yopa oladi.")

    otkazish = request.POST.get("qoldiq_otkazish") == "1"
    yangi_nomi = request.POST.get("yangi_nomi", "").strip()[:100]

    with transaction.atomic():
        Obyekt.objects.select_for_update().get(pk=obyekt.pk)
        eski = obyekt.joriy_davr()
        qoldiq = eski.qoldiq
        bugun = timezone.localdate()

        eski.yopilgan = bugun
        eski.yopgan = request.user
        eski.save(update_fields=["yopilgan", "yopgan"])

        yangi = HisobDavri.objects.create(
            obyekt=obyekt, raqam=eski.raqam + 1, nomi=yangi_nomi, boshlangan=bugun
        )

        tavsilot = f"{davr_nomi(eski)} yopildi (qoldiq: {son(qoldiq)} so‘m). {davr_nomi(yangi)} 0 dan boshlandi."
        if otkazish and qoldiq > 0:
            Avans.objects.create(
                obyekt=obyekt, davr=yangi, sana=bugun, summa=qoldiq, valyuta="UZS",
                izoh=f"{davr_nomi(eski)}dan o‘tgan qoldiq", kiritgan_xodim=request.user,
            )
            tavsilot += f" Qoldiq {son(qoldiq)} so‘m yangi davrga avans sifatida o‘tkazildi."
        elif otkazish and qoldiq < 0:
            Xarajat.objects.create(
                obyekt=obyekt, davr=yangi, sana=bugun, mahsulot_nomi=f"{davr_nomi(eski)}dan o‘tgan qarz",
                miqdor=Decimal("1"), birlik="xizmat", dona_narxi=-qoldiq, kiritgan_xodim=request.user,
            )
            tavsilot += f" Qarz {son(-qoldiq)} so‘m yangi davrga xarajat sifatida o‘tkazildi."

        log_yoz(obyekt, request.user, "Davr yopildi", tavsilot)

    messages.success(request, f"{davr_nomi(eski)} yopildi. {davr_nomi(yangi)} 0 dan boshlandi.")
    return redirect("obyekt_detail", pk=obyekt.id)


@login_required
def obyekt_ochirish(request, pk):
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, pk)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi obyektni o‘chira oladi.")

    if request.method == "POST":
        nomi = obyekt.nomi
        obyekt.delete()
        messages.success(request, f"{nomi} obyekti butunlay o‘chirildi.")
        return redirect("dashboard")

    return redirect("obyekt_detail", pk=obyekt.id)


# ==================== OBYEKT VA A'ZOLAR BOSHQARUVI ====================

@login_required
def obyekt_qoshish(request):
    if request.method == "POST":
        nomi = request.POST.get("nomi", "").strip()
        if nomi:
            obyekt = Obyekt.objects.create(nomi=nomi, ega=request.user)
            obyekt.joriy_davr()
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
            messages.success(request, f"{nomi} obyekti yaratildi.")
    return redirect("dashboard")


@login_required
def obyekt_holat_ozgartir(request, pk):
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, pk)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi holatni o‘zgartira oladi.")
    if request.method == "POST":
        obyekt.faolmi = not obyekt.faolmi
        obyekt.save(update_fields=["faolmi"])
    return redirect(obyekt_url(obyekt.id, "guruh"))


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

    return redirect(obyekt_url(obyekt.id, "guruh"))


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

    return redirect(obyekt_url(obyekt.id, "guruh"))


@login_required
def azo_ochirish(request, azo_id):
    azo = get_object_or_404(ObyektAzosi, pk=azo_id)
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, azo.obyekt_id)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi a’zoni o‘chira oladi.")

    if request.method == "POST" and azo.foydalanuvchi_id != obyekt.ega_id:
        azo.delete()
        messages.success(request, "A’zo obyekt tarkibidan chiqarildi.")

    return redirect(obyekt_url(obyekt.id, "guruh"))


@login_required
@require_POST
def taklif_bekor(request, token):
    """Taklif havolasini bekor qilish (noto‘g‘ri odamga yuborilgan bo‘lsa)."""
    taklif = get_object_or_404(TaklifHavolasi, token=token)
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, taklif.obyekt_id)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi havolani bekor qila oladi.")
    taklif.delete()
    if fetch_sorovmi(request):
        return JsonResponse({"ok": True})
    messages.success(request, "Taklif havolasi bekor qilindi.")
    return redirect(obyekt_url(obyekt.id, "guruh"))


@login_required
def dollar_kursi_json(request):
    """Bugungi dollar kursi (Markaziy bank). Avans oynasida avtomatik qo‘yiladi."""
    kurs = dollar_kursi()
    if not kurs:
        return JsonResponse({"ok": False})
    return JsonResponse({"ok": True, "kurs": str(kurs["kurs"]), "sana": kurs["sana"], "manba": kurs["manba"]})


@login_required
def taklif_yaratish(request, obyekt_id):
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, obyekt_id)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi taklif havolasi yarata oladi.")

    if request.method == "POST":
        rol = request.POST.get("rol", "klient")
        if rol not in dict(ObyektAzosi.ROL_TANLOVI):
            rol = "klient"
        taklif = TaklifHavolasi.objects.create(
            obyekt=obyekt,
            yaratgan=request.user,
            rol=rol,
            token=secrets.token_urlsafe(24),
        )
        if fetch_sorovmi(request):
            return JsonResponse({
                "ok": True,
                "url": request.build_absolute_uri(reverse("taklif_qabul_qilish", args=[taklif.token])),
                "token": taklif.token,
                "rol": taklif.get_rol_display(),
                "tugash": timezone.localtime(taklif.tugash_vaqti).strftime("%d.%m %H:%M"),
                "bekor_url": reverse("taklif_bekor", args=[taklif.token]),
            })
        messages.success(request, "Bir martalik taklif havolasi yaratildi.")

    return redirect(obyekt_url(obyekt.id, "guruh"))


# ==================== XARAJAT VA AVANS CRUD + LOGLAR ====================

@login_required
def xarajat_qoshish(request):
    if request.method == "POST":
        obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, request.POST.get("obyekt"))
        if not ruxsat["xarajat_qoshish"]:
            raise PermissionDenied("Sizda bu obyektga xarajat qo‘shish ruxsati yo‘q.")

        sana = request.POST.get("sana") or timezone.localdate()
        oldingi_qoldiq = joriy_qoldiq(obyekt)

        if request.POST.get("tur") == "usta":
            usta = request.POST.get("usta", "").strip()[:120]
            summa = raqam(request.POST.get("usta_summa"))
            if usta and summa > 0:
                ish = request.POST.get("ish_nomi", "").strip() or "Usta haqi"
                Xarajat.objects.create(
                    obyekt=obyekt, sana=sana, mahsulot_nomi=ish, usta=usta,
                    miqdor=Decimal("1"), birlik="xizmat", dona_narxi=summa, kiritgan_xodim=request.user,
                )
                log_yoz(obyekt, request.user, "Usta haqi to‘landi", f"{usta} — {ish}: {son(summa)} so‘m")
                minus_tekshir(request, obyekt, oldingi_qoldiq,
                              f"Oxirgi xarajat: {usta} (usta haqi) — {telegram_xabar.pul(summa)} so‘m")
            else:
                messages.error(request, "Usta ismi va summasini kiriting.")
            return redirect(xavfsiz_referer(request) or "dashboard")

        nomlar = request.POST.getlist("mahsulot_nomi[]")
        kategoriyalar = request.POST.getlist("kategoriya[]")
        miqdorlar = request.POST.getlist("miqdor[]")
        birliklar = request.POST.getlist("birlik[]")
        narxlar = request.POST.getlist("dona_narxi[]")

        qoshilganlar = []
        for i in range(len(nomlar)):
            nomi = nomlar[i].strip()
            if not nomi:
                continue
            kat_id = kategoriyalar[i] if i < len(kategoriyalar) and kategoriyalar[i] else None
            miqdor = raqam(miqdorlar[i], "1") if i < len(miqdorlar) else Decimal("1")
            birlik = birliklar[i] if i < len(birliklar) and birliklar[i] else "dona"
            narx = raqam(narxlar[i]) if i < len(narxlar) else Decimal("0")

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
                f"{x.mahsulot_nomi} — {son(x.miqdor)} {x.get_birlik_display().lower()} × {son(x.dona_narxi)} = {son(x.jami_uzs)} so‘m",
            )
            qoshilganlar.append(x)

        if qoshilganlar:
            if len(qoshilganlar) == 1:
                x = qoshilganlar[0]
                sabab = f"Oxirgi xarajat: {x.mahsulot_nomi} — {telegram_xabar.pul(x.jami_uzs)} so‘m"
            else:
                jami = sum((x.jami_uzs for x in qoshilganlar), Decimal("0"))
                sabab = f"Oxirgi xarajatlar: {len(qoshilganlar)} ta, jami {telegram_xabar.pul(jami)} so‘m"
            minus_tekshir(request, obyekt, oldingi_qoldiq, sabab)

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
        oldingi_qoldiq = joriy_qoldiq(obyekt)

        sana = request.POST.get("sana")
        if sana:
            xarajat.sana = sana
        xarajat.mahsulot_nomi = request.POST.get("mahsulot_nomi",
                                                 xarajat.mahsulot_nomi).strip() or xarajat.mahsulot_nomi
        if "kategoriya" in request.POST:
            kat_id = request.POST.get("kategoriya")
            xarajat.kategoriya_id = int(kat_id) if kat_id else None
        if "usta" in request.POST:
            xarajat.usta = request.POST.get("usta", "").strip()[:120]
        xarajat.miqdor = raqam(request.POST.get("miqdor"), xarajat.miqdor)
        xarajat.birlik = request.POST.get("birlik") or xarajat.birlik
        xarajat.dona_narxi = raqam(request.POST.get("dona_narxi"), xarajat.dona_narxi)
        xarajat.izoh = request.POST.get("izoh", "").strip()
        xarajat.save()

        log_yoz(
            obyekt,
            request.user,
            "Xarajat o‘zgartirildi",
            (f"{eski_nom} → {xarajat.mahsulot_nomi}" if eski_nom != xarajat.mahsulot_nomi else xarajat.mahsulot_nomi)
            + f" — {son(eski_jami)} so‘m → {son(xarajat.jami_uzs)} so‘m",
        )
        minus_tekshir(request, obyekt, oldingi_qoldiq,
                      f"Xarajat o‘zgartirildi: {xarajat.mahsulot_nomi} — {telegram_xabar.pul(xarajat.jami_uzs)} so‘m")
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
            f"{nom} — {son(jami)} so‘m",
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
        kurs = Decimal("1")
        if valyuta == "USD":
            if request.POST.get("kurs"):
                kurs = raqam(request.POST.get("kurs"))
            else:
                bugungi = dollar_kursi()
                kurs = bugungi["kurs"] if bugungi else Decimal("1")
        summa = raqam(request.POST.get("summa"))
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
            avans_matn(avans) + (f" · {avans.izoh}" if avans.izoh else ""),
        )

    return redirect(xavfsiz_referer(request) or "dashboard")


@login_required
def avans_tahrirlash(request, pk):
    avans = get_object_or_404(Avans, pk=pk)
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, avans.obyekt_id)
    if not ruxsat["tahrirlash"]:
        raise PermissionDenied("Sizda bu avansni tahrirlash ruxsati yo‘q.")

    if request.method == "POST":
        eski_matn = avans_matn(avans)
        oldingi_qoldiq = joriy_qoldiq(obyekt)

        sana = request.POST.get("sana")
        if sana:
            avans.sana = sana

        summa_raw = request.POST.get("summa")
        if summa_raw not in (None, ""):
            avans.summa = raqam(summa_raw)

        valyuta_raw = request.POST.get("valyuta")
        if valyuta_raw in ("UZS", "USD"):
            avans.valyuta = valyuta_raw

        kurs_raw = request.POST.get("kurs")
        if avans.valyuta == "USD":
            if kurs_raw not in (None, ""):
                avans.kurs = raqam(kurs_raw)
            elif not avans.kurs or avans.kurs == 1:
                bugungi = dollar_kursi()
                if bugungi:
                    avans.kurs = bugungi["kurs"]
        else:
            avans.kurs = Decimal("1")

        avans.izoh = request.POST.get("izoh", "").strip()
        avans.save()

        log_yoz(
            obyekt,
            request.user,
            "Avans o‘zgartirildi",
            f"{eski_matn} → {avans_matn(avans)}",
        )
        minus_tekshir(request, obyekt, oldingi_qoldiq, "Sabab: avans summasi o‘zgartirildi.")
        messages.success(request, "Avans o‘zgartirildi va logga yozildi.")

    return redirect("obyekt_detail", pk=obyekt.id)


@login_required
def avans_ochirish(request, pk):
    avans = get_object_or_404(Avans, pk=pk)
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, avans.obyekt_id)
    if not ruxsat["tahrirlash"]:
        raise PermissionDenied("Sizda bu avansni o‘chirish ruxsati yo‘q.")

    if request.method == "POST":
        matn = avans_matn(avans)
        oldingi_qoldiq = joriy_qoldiq(obyekt)
        avans.delete()

        log_yoz(
            obyekt,
            request.user,
            "Avans o‘chirildi",
            f"{matn} o‘chirildi",
        )
        minus_tekshir(request, obyekt, oldingi_qoldiq, "Sabab: avans o‘chirildi.")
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
            messages.success(request, f"{nomi} kategoriyasi qo‘shildi.")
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

def _excel_sana(qiymat):
    try:
        return date.fromisoformat(qiymat) if qiymat else None
    except ValueError:
        return None


def _sana_filtr(qs, dan, gacha, maydon="sana"):
    if dan:
        qs = qs.filter(**{f"{maydon}__gte": dan})
    if gacha:
        qs = qs.filter(**{f"{maydon}__lte": gacha})
    return qs


@login_required
def excel_export(request, pk=None):
    """Excel hisobot.

    /excel/obyekt/<pk>/            — butun loyiha (barcha davrlar alohida bo'limlarda)
    /excel/obyekt/<pk>/?davr=<id>  — faqat bitta hisob davri
    /excel/?dan=...&gacha=...      — barcha obyektlar, sanalar oralig'i bo'yicha (+ "Xulosa" varag'i)
    """
    wb = openpyxl.Workbook()
    ws = wb.active

    header_font = Font(bold=True, color="FFFFFF")
    kirim_fill = PatternFill(start_color="065F46", end_color="065F46", fill_type="solid")
    chiqim_fill = PatternFill(start_color="7F1D1D", end_color="7F1D1D", fill_type="solid")
    obyekt_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    davr_fill = PatternFill(start_color="7A5A2D", end_color="7A5A2D", fill_type="solid")
    jami_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    bold_font = Font(bold=True)
    num_fmt = "#,##0"

    holat = {"qator": 1}

    def sarlavha_qator(matn, fill):
        q = holat["qator"]
        ws.merge_cells(start_row=q, start_column=1, end_row=q, end_column=8)
        cell = ws.cell(row=q, column=1, value=matn)
        cell.font = header_font
        cell.fill = fill
        cell.alignment = Alignment(horizontal="left", vertical="center")
        holat["qator"] += 1

    def ustun_sarlavhalari(ustunlar, fill):
        for col_idx, nom in enumerate(ustunlar, start=1):
            cell = ws.cell(row=holat["qator"], column=col_idx, value=nom)
            cell.font = header_font
            cell.fill = fill
            cell.alignment = Alignment(horizontal="center")
        holat["qator"] += 1

    def jami_qator(nomi, qiymat, ustun=3, rang=None):
        ws.append([""] * (ustun - 1) + [nomi] + [""] * (7 - ustun) + [float(qiymat)])
        q = holat["qator"]
        ws.cell(row=q, column=ustun).font = bold_font
        ws.cell(row=q, column=8).font = Font(bold=True, color=rang) if rang else bold_font
        ws.cell(row=q, column=8).number_format = num_fmt
        holat["qator"] += 1

    def blok(avanslar, xarajatlar, loglar, avans_korsat):
        """Bitta obyekt yoki davr uchun avans + xarajat jadvali. (avans_jami, xarajat_jami) qaytaradi."""
        avans_sum = Decimal("0")
        xarajat_sum = Decimal("0")

        if avans_korsat:
            sarlavha_qator("KIRIM (AVANSLAR)", kirim_fill)
            ustun_sarlavhalari(
                ["Sana", "Valyuta", "Kurs", "Asl summa", "Izoh / O‘zgarish", "Kiritgan", "", "Summa (so‘m)"],
                kirim_fill,
            )
            for a in avanslar.select_related("kiritgan_xodim").order_by("sana", "id"):
                avans_sum += a.summa_uzs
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
                ws.cell(row=holat["qator"], column=4).number_format = "#,##0.00"
                ws.cell(row=holat["qator"], column=8).number_format = num_fmt
                holat["qator"] += 1

            for lg in loglar:
                ws.append([
                    timezone.localtime(lg.yaratilgan_sana).strftime("%d.%m.%Y"),
                    "LOG",
                    "",
                    "",
                    f"{lg.amal_turi}: {lg.tavsilot}",
                    lg.foydalanuvchi.first_name or lg.foydalanuvchi.username if lg.foydalanuvchi else "-",
                    "",
                    "",
                ])
                ws.cell(row=holat["qator"], column=5).font = Font(italic=True, color="B45309")
                holat["qator"] += 1

            jami_qator("JAMI KIRIM (AVANS):", avans_sum, ustun=5)
            holat["qator"] += 1

        sarlavha_qator("CHIQIM (XARAJATLAR)", chiqim_fill)
        ustun_sarlavhalari(
            ["Sana", "Usta", "Mahsulot / Xizmat", "Miqdor", "Birlik", "Narxi (so‘m)", "Kiritgan", "Jami (so‘m)"],
            chiqim_fill,
        )
        for x in xarajatlar.select_related("kategoriya", "kiritgan_xodim").order_by("sana", "id"):
            qator_jami = x.miqdor * x.dona_narxi
            xarajat_sum += qator_jami
            ws.append([
                x.sana.strftime("%d.%m.%Y"),
                x.usta or "-",
                x.mahsulot_nomi,
                float(x.miqdor),
                x.birlik,
                float(x.dona_narxi),
                x.kiritgan_xodim.first_name or x.kiritgan_xodim.username if x.kiritgan_xodim else "-",
                float(qator_jami),
            ])
            ws.cell(row=holat["qator"], column=6).number_format = num_fmt
            ws.cell(row=holat["qator"], column=8).number_format = num_fmt
            holat["qator"] += 1

        jami_qator("JAMI CHIQIM (XARAJAT):", xarajat_sum)

        if avans_korsat:
            qoldiq = avans_sum - xarajat_sum
            jami_qator("JAMI AVANS:", avans_sum)
            jami_qator("JAMI CHIQIM:", xarajat_sum)
            jami_qator(
                "QOLDIQ:" if qoldiq >= 0 else "YETMADI:", qoldiq,
                rang="047857" if qoldiq >= 0 else "B91C1C",
            )
            holat["qator"] += 1

        holat["qator"] += 1
        return avans_sum, xarajat_sum

    def avans_loglari(ob, dan=None, gacha=None):
        qs = ob.loglar.filter(amal_turi__icontains="Avans").filter(
            Q(amal_turi__icontains="o‘zgartirildi") | Q(amal_turi__icontains="o‘chirildi")
        )
        return list(_sana_filtr(qs, dan, gacha, "yaratilgan_sana__date").select_related("foydalanuvchi")
                    .order_by("yaratilgan_sana", "id"))

    def umumiy_jami(sarlavha, avans_jami, xarajat_jami, prefiks):
        sarlavha_qator(sarlavha, jami_fill)
        qoldiq = avans_jami - xarajat_jami
        jami_qator(f"{prefiks} AVANS:", avans_jami)
        jami_qator(f"{prefiks} CHIQIM:", xarajat_jami)
        jami_qator(
            f"{prefiks} QOLDIQ:" if qoldiq >= 0 else f"{prefiks} YETMADI:", qoldiq,
            rang="047857" if qoldiq >= 0 else "B91C1C",
        )

    if pk:
        obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, pk)
        if not ruxsat["excel_yuklash"]:
            raise PermissionDenied("Sizda Excel yuklab olish ruxsati yo‘q.")
        avans_korsat = ruxsat["avans_korish"]
        obyekt.joriy_davr()
        davr_param = request.GET.get("davr", "")
        if davr_param and davr_param != "hammasi":
            davrlar = [get_object_or_404(HisobDavri, pk=davr_param, obyekt=obyekt)]
            fayl_nomi = f"{obyekt.nomi}_{davrlar[0].sarlavha}.xlsx"
        else:
            davrlar = list(obyekt.davrlar.order_by("raqam"))
            fayl_nomi = f"{obyekt.nomi}_hisobot.xlsx"
        ws.title = "Hisobot"

        sarlavha_qator(f"OBYEKT: {obyekt.nomi}", obyekt_fill)
        loyiha_avans = loyiha_xarajat = Decimal("0")
        for davr in davrlar:
            oxiri = davr.yopilgan.strftime("%d.%m.%Y") if davr.yopilgan else "hozirgacha"
            sarlavha_qator(
                f"{davr.sarlavha.upper()}: {davr.boshlangan.strftime('%d.%m.%Y')} — {oxiri}", davr_fill
            )
            a_sum, x_sum = blok(
                davr.avanslar.all(), davr.xarajatlar.all(),
                avans_loglari(obyekt, davr.boshlangan if davr.raqam > 1 else None, davr.yopilgan),
                avans_korsat,
            )
            loyiha_avans += a_sum
            loyiha_xarajat += x_sum

        if len(davrlar) > 1 and avans_korsat:
            umumiy_jami("BUTUN LOYIHA BO‘YICHA JAMI (BARCHA DAVRLAR)", loyiha_avans, loyiha_xarajat, "LOYIHA")
    else:
        dan = _excel_sana(request.GET.get("dan"))
        gacha = _excel_sana(request.GET.get("gacha"))
        obyektlar_qs = (
            foydalanuvchi_obyektlari(request.user)
            .filter(Q(ega=request.user) | Q(azolar__foydalanuvchi=request.user, azolar__excel_yuklash=True))
            .distinct()
        )
        if request.GET.get("holat") == "faol":
            obyektlar_qs = obyektlar_qs.filter(faolmi=True)
        obyektlar = list(obyektlar_qs)

        if dan or gacha:
            fayl_nomi = f"hisobot_{dan or 'boshidan'}_{gacha or 'hozirgacha'}.xlsx"
            oraliq = f"{dan.strftime('%d.%m.%Y') if dan else 'boshidan'} — {gacha.strftime('%d.%m.%Y') if gacha else 'hozirgacha'}"
        else:
            fayl_nomi = "barcha_obyektlar_hisobot.xlsx"
            oraliq = "Barcha vaqt"
        ws.title = "Umumiy hisobot"

        sarlavha_qator(f"HISOBOT: {oraliq}", jami_fill)
        holat["qator"] += 1

        xulosa = []
        umumiy_avans = umumiy_xarajat = Decimal("0")
        for ob in obyektlar:
            avanslar = _sana_filtr(ob.avanslar.all(), dan, gacha)
            xarajatlar = _sana_filtr(ob.xarajatlar.all(), dan, gacha)
            if (dan or gacha) and not avanslar.exists() and not xarajatlar.exists():
                continue
            sarlavha_qator(f"OBYEKT: {ob.nomi}", obyekt_fill)
            a_sum, x_sum = blok(avanslar, xarajatlar, avans_loglari(ob, dan, gacha), True)
            umumiy_avans += a_sum
            umumiy_xarajat += x_sum
            xulosa.append((ob, a_sum, x_sum))

        umumiy_jami("BARCHA OBYEKTLAR BO‘YICHA UMUMIY JAMI", umumiy_avans, umumiy_xarajat, "UMUMIY")

        # Ikkinchi varaq: har bir obyekt bitta qatorda
        xs = wb.create_sheet("Xulosa")
        xs.append([f"Hisobot: {oraliq}"])
        xs.cell(row=1, column=1).font = Font(bold=True, size=13)
        xs.append([])
        xs.append(["Obyekt", "Holati", "Avans (so‘m)", "Xarajat (so‘m)", "Qoldiq (so‘m)"])
        for col in range(1, 6):
            c = xs.cell(row=3, column=col)
            c.font = header_font
            c.fill = obyekt_fill
        for ob, a_sum, x_sum in xulosa:
            xs.append([ob.nomi, "Faol" if ob.faolmi else "Tugagan", float(a_sum), float(x_sum), float(a_sum - x_sum)])
            q = xs.max_row
            for col in (3, 4, 5):
                xs.cell(row=q, column=col).number_format = num_fmt
            xs.cell(row=q, column=5).font = Font(color="047857" if a_sum - x_sum >= 0 else "B91C1C")
        xs.append(["JAMI", "", float(umumiy_avans), float(umumiy_xarajat), float(umumiy_avans - umumiy_xarajat)])
        q = xs.max_row
        for col in range(1, 6):
            xs.cell(row=q, column=col).font = bold_font
        for col in (3, 4, 5):
            xs.cell(row=q, column=col).number_format = num_fmt
        for i, w in enumerate([32, 12, 18, 18, 18], start=1):
            xs.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w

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

@login_required
def pdf_export(request, pk):
    """PDF hisobot: /pdf/obyekt/<pk>/ (butun loyiha) yoki ?davr=<id> (bitta davr)."""
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, pk)
    if not ruxsat["excel_yuklash"]:
        raise PermissionDenied("Sizda hisobot yuklab olish ruxsati yo‘q.")
    obyekt.joriy_davr()
    davr_param = request.GET.get("davr", "")
    if davr_param and davr_param != "hammasi":
        davrlar = [get_object_or_404(HisobDavri, pk=davr_param, obyekt=obyekt)]
        fayl_nomi = f"{obyekt.nomi}_{davrlar[0].sarlavha}.pdf"
    else:
        davrlar = list(obyekt.davrlar.order_by("raqam"))
        fayl_nomi = f"{obyekt.nomi}_hisobot.pdf"

    from .pdf_hisobot import pdf_yarat

    javob = HttpResponse(pdf_yarat(obyekt, davrlar, ruxsat["avans_korish"]), content_type="application/pdf")
    javob["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(fayl_nomi)}"
    return javob
