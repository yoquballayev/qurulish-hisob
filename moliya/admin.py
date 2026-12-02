from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import Avans, Kategoriya, Obyekt, Xarajat


@admin.register(Kategoriya)
class KategoriyaAdmin(ModelAdmin):
    list_display = ("nomi",)
    search_fields = ("nomi",)


@admin.register(Obyekt)
class ObyektAdmin(ModelAdmin):
    list_display = ("nomi", "faolmi", "yaratilgan_sana")
    list_filter = ("faolmi",)
    search_fields = ("nomi",)


@admin.register(Avans)
class AvansAdmin(ModelAdmin):
    list_display = ("obyekt", "sana", "summa", "valyuta", "summa_uzs", "izoh")
    list_filter = ("obyekt", "valyuta", "sana")
    search_fields = ("obyekt__nomi", "izoh")


@admin.register(Xarajat)
class XarajatAdmin(ModelAdmin):
    list_display = ("obyekt", "sana", "mahsulot_nomi", "kategoriya", "miqdor", "birlik", "dona_narxi", "jami_uzs")
    list_filter = ("obyekt", "kategoriya", "sana")
    search_fields = ("mahsulot_nomi", "obyekt__nomi", "izoh")