from decimal import Decimal
from django.db.models import Prefetch, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from .models import Avans, Kategoriya, Obyekt, Xarajat


def dashboard(request):
    holat = request.GET.get("holat", "faol")  # faol | tugagan | barchasi

    obyektlar = Obyekt.objects.prefetch_related(
        Prefetch("xarajatlar", queryset=Xarajat.objects.select_related("kategoriya").order_by("-sana", "-id"))
    )

    if holat == "faol":
        obyektlar = obyektlar.filter(faolmi=True)
    elif holat == "tugagan":
        obyektlar = obyektlar.filter(faolmi=False)

    avans_qs = Avans.objects.filter(obyekt__in=obyektlar)
    xarajat_qs = Xarajat.objects.filter(obyekt__in=obyektlar)

    umumiy_avans = avans_qs.aggregate(jami=Sum("summa_uzs"))["jami"] or Decimal("0")
    umumiy_xarajat = xarajat_qs.aggregate(jami=Sum("jami_uzs"))["jami"] or Decimal("0")
    umumiy_qoldiq = umumiy_avans - umumiy_xarajat

    context = {
        "holat": holat,
        "obyektlar": obyektlar,
        "barcha_faol_obyektlar": Obyekt.objects.filter(faolmi=True),
        "kategoriyalar": Kategoriya.objects.all(),
        "mahsulot_takliflari": Xarajat.objects.values_list("mahsulot_nomi", flat=True).distinct(),
        "umumiy_avans": umumiy_avans,
        "umumiy_xarajat": umumiy_xarajat,
        "umumiy_qoldiq": umumiy_qoldiq,
        "birliklar": Xarajat.BIRLIK_TANLOVI,
        "bugun": timezone.localdate().isoformat(),
    }
    return render(request, "moliya/dashboard.html", context)


def obyekt_detail(request, pk):
    obyekt = get_object_or_404(Obyekt, pk=pk)
    xarajatlar = obyekt.xarajatlar.select_related("kategoriya").order_by("-sana", "-id")
    avanslar = obyekt.avanslar.order_by("-sana", "-id")

    context = {
        "obyekt": obyekt,
        "xarajatlar": xarajatlar,
        "avanslar": avanslar,
        "kategoriyalar": Kategoriya.objects.all(),
        "birliklar": Xarajat.BIRLIK_TANLOVI,
        "bugun": timezone.localdate().isoformat(),
    }
    return render(request, "moliya/obyekt_detail.html", context)


def obyekt_qoshish(request):
    if request.method == "POST":
        obyekt_nomi = request.POST.get("nomi", "").strip()
        if obyekt_nomi:
            Obyekt.objects.create(nomi=obyekt_nomi, faolmi=True)
    return redirect("dashboard")


def obyekt_holat_ozgartir(request, pk):
    if request.method == "POST":
        obyekt = get_object_or_404(Obyekt, pk=pk)
        obyekt.faolmi = not obyekt.faolmi
        obyekt.save()
    return redirect(request.META.get("HTTP_REFERER", "dashboard"))


def xarajat_qoshish(request):
    if request.method == "POST":
        obyekt = get_object_or_404(Obyekt, id=request.POST.get("obyekt"))
        sana = request.POST.get("sana") or timezone.localdate()
        xodim = request.user if request.user.is_authenticated else None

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
                    kiritgan_xodim=xodim,
                )
            )

        if yangi_xarajatlar:
            Xarajat.objects.bulk_create(yangi_xarajatlar)

    return redirect(request.META.get("HTTP_REFERER", "dashboard"))


def avans_qoshish(request):
    if request.method == "POST":
        obyekt = get_object_or_404(Obyekt, id=request.POST.get("obyekt"))
        valyuta = request.POST.get("valyuta", "UZS")
        kurs = Decimal(request.POST.get("kurs") or "1")

        Avans.objects.create(
            obyekt=obyekt,
            sana=request.POST.get("sana") or timezone.localdate(),
            summa=Decimal(request.POST.get("summa") or "0"),
            valyuta=valyuta,
            kurs=kurs,
            izoh=request.POST.get("izoh", ""),
            kiritgan_xodim=request.user if request.user.is_authenticated else None,
        )
    return redirect(request.META.get("HTTP_REFERER", "dashboard"))


def excel_export(request, pk=None):
    wb = openpyxl.Workbook()
    ws = wb.active

    if pk:
        obyektlar = [get_object_or_404(Obyekt, pk=pk)]
        fayl_nomi = f"{obyektlar[0].nomi}_hisobot.xlsx"
        ws.title = "Hisobot"
    else:
        obyektlar = Obyekt.objects.all()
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

    jami_avans = sum((ob.jami_avans for ob in obyektlar), Decimal("0"))
    qoldiq = jami_avans - jami_xarajat

    ws.append(["", "", "", "JAMI XARAJAT:", "", "", "", float(jami_xarajat)])
    ws.cell(row=qator, column=4).font = bold_font
    ws.cell(row=qator, column=8).font = bold_font
    ws.cell(row=qator, column=8).number_format = num_fmt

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
