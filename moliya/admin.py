from django.contrib import admin
from django.utils.html import format_html
from unfold.admin import ModelAdmin
from .models import Firma, Obyekt, Kategoriya, Avans, Xarajat


def pul_format(summa):
    """1250000 -> 1 250 000 so‘m ko‘rinishiga keltiradi"""
    return f"{summa:,.0f}".replace(",", " ") + " so‘m"


@admin.register(Firma)
class FirmaAdmin(ModelAdmin):
    list_display = ("nomi", "telefon", "yaratilgan_sana")
    search_fields = ("nomi", "telefon")


@admin.register(Obyekt)
class ObyektAdmin(ModelAdmin):
    list_display = (
        "nomi",
        "firma",
        "faolmi",
        "avans_korsatish",
        "xarajat_korsatish",
        "qoldiq_korsatish",
    )
    list_filter = ("firma", "faolmi")
    search_fields = ("nomi", "firma__nomi")

    @admin.display(description="Jami Avans")
    def avans_korsatish(self, obj):
        return pul_format(obj.jami_avans)

    @admin.display(description="Jami Xarajat")
    def xarajat_korsatish(self, obj):
        return pul_format(obj.jami_xarajat)

    @admin.display(description="Qoldiq (Balans)")
    def qoldiq_korsatish(self, obj):
        qoldiq = obj.qoldiq
        rang = "#16a34a" if qoldiq >= 0 else "#dc2626"  # yashil yoki qizil
        return format_html(
            '<span style="color: {}; font-weight: bold;">{}</span>',
            rang,
            pul_format(qoldiq),
        )


@admin.register(Kategoriya)
class KategoriyaAdmin(ModelAdmin):
    list_display = ("nomi",)
    search_fields = ("nomi",)


@admin.register(Avans)
class AvansAdmin(ModelAdmin):
    list_display = ("sana", "obyekt", "summa", "valyuta", "kurs", "summa_uzs_korsatish", "kiritgan_xodim")
    list_filter = ("obyekt__firma", "obyekt", "valyuta", "sana")
    search_fields = ("obyekt__nomi", "izoh")
    readonly_fields = ("summa_uzs", "kiritgan_xodim", "yaratilgan_sana")

    @admin.display(description="Jami (so‘mda)")
    def summa_uzs_korsatish(self, obj):
        return pul_format(obj.summa_uzs)

    def save_model(self, request, obj, form, change):
        if not obj.kiritgan_xodim:
            obj.kiritgan_xodim = request.user
        super().save_model(request, obj, form, change)


@admin.register(Xarajat)
class XarajatAdmin(ModelAdmin):
    list_display = (
        "sana",
        "obyekt",
        "kategoriya",
        "mahsulot_nomi",
        "miqdor",
        "birlik",
        "jami_uzs_korsatish",
        "kiritgan_xodim",
    )
    list_filter = ("obyekt__firma", "obyekt", "kategoriya", "sana")
    search_fields = ("mahsulot_nomi", "obyekt__nomi", "izoh")
    readonly_fields = ("jami_uzs", "kiritgan_xodim", "yaratilgan_sana")

    @admin.display(description="Jami summa")
    def jami_uzs_korsatish(self, obj):
        return pul_format(obj.jami_uzs)

    def save_model(self, request, obj, form, change):
        if not obj.kiritgan_xodim:
            obj.kiritgan_xodim = request.user
        super().save_model(request, obj, form, change)