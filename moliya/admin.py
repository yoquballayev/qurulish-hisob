from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import Avans, HisobDavri, Kategoriya, Obyekt, ObyektAzosi, TaklifHavolasi, TelegramOTP, Xarajat


@admin.register(Kategoriya)
class KategoriyaAdmin(ModelAdmin):
    list_display = ("nomi", "ega")
    list_filter = ("ega",)
    search_fields = ("nomi",)


@admin.register(Obyekt)
class ObyektAdmin(ModelAdmin):
    list_display = ("nomi", "ega", "faolmi", "yaratilgan_sana")
    list_filter = ("faolmi", "ega")
    search_fields = ("nomi",)


@admin.register(HisobDavri)
class HisobDavriAdmin(ModelAdmin):
    list_display = ("obyekt", "raqam", "nomi", "boshlangan", "yopilgan", "yopgan")
    list_filter = ("obyekt",)
    search_fields = ("obyekt__nomi", "nomi")


@admin.register(ObyektAzosi)
class ObyektAzosiAdmin(ModelAdmin):
    list_display = ("obyekt", "foydalanuvchi", "rol", "avans_korish", "xarajat_qoshish", "excel_yuklash")
    list_filter = ("rol", "obyekt")
    search_fields = ("obyekt__nomi", "foydalanuvchi__username")


@admin.register(TaklifHavolasi)
class TaklifHavolasiAdmin(ModelAdmin):
    list_display = ("obyekt", "rol", "ishlatilgan", "tugash_vaqti", "yaratgan")
    list_filter = ("rol", "ishlatilgan")


@admin.register(Avans)
class AvansAdmin(ModelAdmin):
    list_display = ("obyekt", "davr", "sana", "summa", "valyuta", "summa_uzs", "izoh")
    list_filter = ("obyekt", "valyuta", "sana")
    search_fields = ("obyekt__nomi", "izoh")


@admin.register(Xarajat)
class XarajatAdmin(ModelAdmin):
    list_display = ("obyekt", "davr", "sana", "mahsulot_nomi", "usta", "miqdor", "birlik", "dona_narxi", "jami_uzs")
    list_filter = ("obyekt", "kategoriya", "sana")
    search_fields = ("mahsulot_nomi", "usta", "obyekt__nomi", "izoh")


@admin.register(TelegramOTP)
class TelegramOTPAdmin(ModelAdmin):
    list_display = ("telefon", "telegram_id", "kod", "ishlatilgan", "yaratilgan_sana")
    list_filter = ("ishlatilgan",)
    search_fields = ("telefon", "kod")