from decimal import Decimal
import re

from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from .models import Avans, Kategoriya, Obyekt, ObyektAzosi, TaklifHavolasi, Xarajat

User = get_user_model()


def telefon_tozalash(raqam: str) -> str:
    """'+998 90 123-45-67' -> '998901234567'"""
    return re.sub(r"\D", "", raqam or "")


def foydalanuvchi_obyektlari(user):
    """Foydalanuvchi egasi bo‘lgan yoki a’zo qilingan barcha obyektlar"""
    return Obyekt.objects.filter(
        Q(ega=user) | Q(azolar__foydalanuvchi=user)
    ).distinct()


def get_obyekt_va_ruxsat(user, obyekt_id):
    """Obyektni va foydalanuvchining undagi ruxsatlarini qaytaradi (ruxsatsiz bo‘lsa 403)"""
    obyekt = get_object_or_404(Obyekt, pk=obyekt_id)

    if obyekt.ega_id == user.id or user.is_superuser:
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
        "egami": azo.rol == "egasi",
        "rol": azo.rol,
        "xarajat_korish": azo.xarajat_korish,
        "avans_korish": azo.avans_korish,
        "xarajat_qoshish": azo.xarajat_qoshish,
        "avans_qoshish": azo.avans_qoshish,
        "tahrirlash": azo.tahrirlash,
        "excel_yuklash": azo.excel_yuklash,
    }


# ==================== AUTH (KIRISH / RO‘YXATDAN O‘TISH) ====================

def kirish(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    next_url = request.GET.get("next") or request.POST.get("next") or ""

    if request.method == "POST":
        telefon = telefon_tozalash(request.POST.get("telefon"))
        parol = request.POST.get("parol", "")

        user = authenticate(request, username=telefon, password=parol)
        if user is not None:
            login(request, user)
            return redirect(next_url or "dashboard")
        messages.error(request, "Telefon raqam yoki parol noto‘g‘ri.")

    return render(request, "moliya/login.html", {"next": next_url})


def royxatdan_otish(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    next_url = request.GET.get("next") or request.POST.get("next") or ""

    if request.method == "POST":
        ism = request.POST.get("ism", "").strip()
        telefon = telefon_tozalash(request.POST.get("telefon"))
        parol = request.POST.get("parol", "")
        parol2 = request.POST.get("parol2", "")

        if len(telefon) < 9:
            messages.error(request, "Telefon raqamni to‘g‘ri kiriting (masalan: +998901234567).")
        elif len(parol) < 6:
            messages.error(request, "Parol kamida 6 ta belgidan iborat bo‘lishi kerak.")
        elif parol != parol2:
            messages.error(request, "Parollar bir-biriga mos kelmadi.")
        elif User.objects.filter(username=telefon).exists():
            messages.error(request, "Bu telefon raqam allaqachon ro‘yxatdan o‘tgan.")
        else:
            user = User.objects.create_user(
                username=telefon,
                password=parol,
                first_name=ism,
            )
            login(request, user)
            return redirect(next_url or "dashboard")

    return render(request, "moliya/register.html", {"next": next_url})


def chiqish(request):
    logout(request)
    return redirect("kirish")


# ==================== ASOSIY SAHIFALAR ====================
# dashboard funksiyasini shunga almashtiring:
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

    # Har bir obyekt uchun foydalanuvchining ruxsatini biriktiramiz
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

    xarajatlar = obyekt.xarajatlar.select_related("kategoriya", "kiritgan_xodim").order_by("-sana", "-id") if ruxsat["xarajat_korish"] else Xarajat.objects.none()
    avanslar = obyekt.avanslar.select_related("kiritgan_xodim").order_by("-sana", "-id") if ruxsat["avans_korish"] else Avans.objects.none()

    azolar = obyekt.azolar.select_related("foydalanuvchi").all() if ruxsat["egami"] else []
    faol_takliflar = obyekt.takliflar.filter(ishlatilgan=False, tugash_vaqti__gt=timezone.now()) if ruxsat["egami"] else []

    context = {
        "obyekt": obyekt,
        "ruxsat": ruxsat,
        "xarajatlar": xarajatlar,
        "avanslar": avanslar,
        "azolar": azolar,
        "faol_takliflar": faol_takliflar,
        "rol_tanlovi": ObyektAzosi.ROL_TANLOVI,
        "kategoriyalar": Kategoriya.objects.filter(Q(ega=request.user) | Q(ega__isnull=True)),
        "birliklar": Xarajat.BIRLIK_TANLOVI,
        "bugun": timezone.localdate().isoformat(),
    }
    return render(request, "moliya/obyekt_detail.html", context)


@login_required
def obyekt_qoshish(request):
    if request.method == "POST":
        obyekt_nomi = request.POST.get("nomi", "").strip()
        if obyekt_nomi:
            obyekt = Obyekt.objects.create(ega=request.user, nomi=obyekt_nomi, faolmi=True)
            ObyektAzosi.objects.create(
                obyekt=obyekt,
                foydalanuvchi=request.user,
                rol="egasi",
                **ObyektAzosi.standart_ruxsatlar("egasi"),
            )
    return redirect("dashboard")


@login_required
def obyekt_holat_ozgartir(request, pk):
    if request.method == "POST":
        obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, pk)
        if not ruxsat["egami"]:
            raise PermissionDenied("Faqat obyekt egasi holatni o‘zgartira oladi.")
        obyekt.faolmi = not obyekt.faolmi
        obyekt.save()
    return redirect(request.META.get("HTTP_REFERER", "dashboard"))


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

        yangi_xarajatlar = []
        for i in range(len(nomlar)):
            nom = nomlar[i].strip()
            if not nom:
                continue

            miqdor = Decimal(miqdorlar[i] or "1")
            narx = Decimal(narxlar[i] or "0")
            kat_id = kategoriyalar[i] if i < len(kategoriyalar) and kategoriyalar[i] else None

            yangi_xarajatlar.append(
                Xarajat(
                    obyekt=obyekt,
                    kategoriya_id=int(kat_id) if kat_id else None,
                    sana=sana,
                    mahsulot_nomi=nom,
                    miqdor=miqdor,
                    birlik=birliklar[i] if i < len(birliklar) else "dona",
                    dona_narxi=narx,
                    jami_uzs=miqdor * narx,
                    kiritgan_xodim=request.user,
                )
            )

        if yangi_xarajatlar:
            Xarajat.objects.bulk_create(yangi_xarajatlar)

    return redirect(request.META.get("HTTP_REFERER", "dashboard"))


@login_required
def avans_qoshish(request):
    if request.method == "POST":
        obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, request.POST.get("obyekt"))
        if not ruxsat["avans_qoshish"]:
            raise PermissionDenied("Sizda bu obyektga avans qo‘shish ruxsati yo‘q.")

        valyuta = request.POST.get("valyuta", "UZS")
        kurs = Decimal(request.POST.get("kurs") or "1")

        Avans.objects.create(
            obyekt=obyekt,
            sana=request.POST.get("sana") or timezone.localdate(),
            summa=Decimal(request.POST.get("summa") or "0"),
            valyuta=valyuta,
            kurs=kurs,
            izoh=request.POST.get("izoh", ""),
            kiritgan_xodim=request.user,
        )
    return redirect(request.META.get("HTTP_REFERER", "dashboard"))


# ==================== A’ZOLAR VA TAKLIF HAVOLASI ====================

@login_required
def azo_qoshish(request, pk):
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, pk)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi a’zo qo‘sha oladi.")

    if request.method == "POST":
        telefon = telefon_tozalash(request.POST.get("telefon"))
        rol = request.POST.get("rol", "klient")
        if rol not in ("usta", "klient", "egasi"):
            rol = "klient"

        user = User.objects.filter(username=telefon).first()
        if not user:
            messages.error(request, f"{telefon} raqamli foydalanuvchi tizimda topilmadi. Unga taklif havolasi yuboring.")
        else:
            ObyektAzosi.objects.update_or_create(
                obyekt=obyekt,
                foydalanuvchi=user,
                defaults={"rol": rol, **ObyektAzosi.standart_ruxsatlar(rol)},
            )
            messages.success(request, f"{user.first_name or user.username} obyektga qo‘shildi.")

    return redirect("obyekt_detail", pk=pk)


@login_required
def azo_ruxsat_ozgartir(request, azo_id):
    azo = get_object_or_404(ObyektAzosi, pk=azo_id)
    _, ruxsat = get_obyekt_va_ruxsat(request.user, azo.obyekt_id)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi ruxsatlarni o‘zgartira oladi.")

    if request.method == "POST":
        azo.xarajat_korish = "xarajat_korish" in request.POST
        azo.avans_korish = "avans_korish" in request.POST
        azo.xarajat_qoshish = "xarajat_qoshish" in request.POST
        azo.avans_qoshish = "avans_qoshish" in request.POST
        azo.tahrirlash = "tahrirlash" in request.POST
        azo.excel_yuklash = "excel_yuklash" in request.POST
        azo.save()
        messages.success(request, "Ruxsatlar saqlandi.")

    return redirect("obyekt_detail", pk=azo.obyekt_id)


@login_required
def azo_ochirish(request, azo_id):
    azo = get_object_or_404(ObyektAzosi, pk=azo_id)
    _, ruxsat = get_obyekt_va_ruxsat(request.user, azo.obyekt_id)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi a’zoni chiqara oladi.")

    obyekt_id = azo.obyekt_id
    if request.method == "POST" and azo.foydalanuvchi_id != azo.obyekt.ega_id:
        azo.delete()
        messages.success(request, "A’zo obyektdan chiqarildi.")

    return redirect("obyekt_detail", pk=obyekt_id)


@login_required
def taklif_yaratish(request, pk):
    obyekt, ruxsat = get_obyekt_va_ruxsat(request.user, pk)
    if not ruxsat["egami"]:
        raise PermissionDenied("Faqat obyekt egasi taklif havolasi yarata oladi.")

    if request.method == "POST":
        rol = request.POST.get("rol", "klient")
        if rol not in ("usta", "klient"):
            rol = "klient"
        TaklifHavolasi.objects.create(obyekt=obyekt, yaratgan=request.user, rol=rol)
        messages.success(request, "Yangi bir martalik taklif havolasi yaratildi (24 soat amal qiladi).")

    return redirect("obyekt_detail", pk=pk)


@login_required
def taklif_qabul(request, token):
    taklif = get_object_or_404(TaklifHavolasi, token=token)
    if not taklif.yaroqlimi:
        messages.error(request, "Bu taklif havolasi eskirgan yoki allaqachon ishlatilgan.")
        return redirect("dashboard")

    ObyektAzosi.objects.update_or_create(
        obyekt=taklif.obyekt,
        foydalanuvchi=request.user,
        defaults={"rol": taklif.rol, **ObyektAzosi.standart_ruxsatlar(taklif.rol)},
    )
    taklif.ishlatilgan = True
    taklif.save()
    messages.success(request, f"Siz «{taklif.obyekt.nomi}» obyektiga qo‘shildingiz!")
    return redirect("obyekt_detail", pk=taklif.obyekt_id)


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
    else:
        obyektlar = foydalanuvchi_obyektlari(request.user).filter(
            Q(ega=request.user) | Q(azolar__foydalanuvchi=request.user, azolar__excel_yuklash=True)
        ).distinct()
        avans_korsat = True
        fayl_nomi = "barcha_obyektlar_hisobot.xlsx"
        ws.title = "Umumiy hisobot"

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    bold_font = Font(bold=True)
    num_fmt = "#,##0"

    ustunlar = ["Sana", "Obyekt", "Kategoriya", "Mahsulot / Xizmat", "Miqdor", "Birlik", "Narxi (so‘m)", "Jami (so‘m)"]
    ws.append(ustunlar)
    for col in range(1, len(ustunlar) + 1):
        cell = ws.cell(row=1, column=col)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    qator = 2
    jami_xarajat = Decimal("0")

    for ob in obyektlar:
        for x in ob.xarajatlar.select_related("kategoriya").order_by("sana", "id"):
            qator_jami = x.miqdor * x.dona_narxi
            jami_xarajat += qator_jami

            ws.append([
                x.sana.strftime("%d.%m.%Y"),
                ob.nomi,
                x.kategoriya.nomi if x.kategoriya else "-",
                x.mahsulot_nomi,
                float(x.miqdor),
                x.birlik,
                float(x.dona_narxi),
                float(qator_jami),
            ])
            ws.cell(row=qator, column=7).number_format = num_fmt
            ws.cell(row=qator, column=8).number_format = num_fmt
            qator += 1

    ws.append(["", "", "", "JAMI XARAJAT:", "", "", "", float(jami_xarajat)])
    ws.cell(row=qator, column=4).font = bold_font
    ws.cell(row=qator, column=8).font = bold_font
    ws.cell(row=qator, column=8).number_format = num_fmt

    if avans_korsat:
        jami_avans = sum((ob.jami_avans for ob in obyektlar), Decimal("0"))
        qoldiq = jami_avans - jami_xarajat

        ws.append(["", "", "", "JAMI AVANS:", "", "", "", float(jami_avans)])
        ws.cell(row=qator + 1, column=4).font = bold_font
        ws.cell(row=qator + 1, column=8).font = bold_font
        ws.cell(row=qator + 1, column=8).number_format = num_fmt

        ws.append(["", "", "", "QOLDIQ (BALANS):", "", "", "", float(qoldiq)])
        ws.cell(row=qator + 2, column=4).font = bold_font
        ws.cell(row=qator + 2, column=8).font = bold_font
        ws.cell(row=qator + 2, column=8).number_format = num_fmt

    kengliklar = [12, 22, 18, 32, 10, 10, 15, 18]
    for i, w in enumerate(kengliklar, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="{fayl_nomi}"'
    wb.save(response)
    return response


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