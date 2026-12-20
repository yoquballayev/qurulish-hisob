from django.urls import path
from . import views

urlpatterns = [
    path("kirish/", views.kirish_view, name="kirish"),
    path("royxatdan-otish/", views.royxatdan_otish_view, name="royxatdan_otish"),
    path("chiqish/", views.chiqish_view, name="chiqish"),

    path("", views.dashboard, name="dashboard"),
    path("obyekt/<int:pk>/", views.obyekt_detail, name="obyekt_detail"),
    path("obyekt/qoshish/", views.obyekt_qoshish, name="obyekt_qoshish"),
    path("obyekt/<int:pk>/holat/", views.obyekt_holat_ozgartir, name="obyekt_holat_ozgartir"),
    path("obyekt/<int:pk>/davr/yopish/", views.davr_yopish, name="davr_yopish"),

    path("obyekt/<int:obyekt_id>/azo/qoshish/", views.azo_qoshish, name="azo_qoshish"),
    path("azo/<int:azo_id>/ruxsat/", views.azo_ruxsat_ozgartir, name="azo_ruxsat_ozgartir"),
    path("azo/<int:azo_id>/ochirish/", views.azo_ochirish, name="azo_ochirish"),
    path("obyekt/<int:obyekt_id>/taklif/", views.taklif_yaratish, name="taklif_yaratish"),
    path("join/<str:token>/", views.taklif_qabul_qilish, name="taklif_qabul_qilish"),
    path("taklif/<str:token>/bekor/", views.taklif_bekor, name="taklif_bekor"),
    path("kurs/dollar/", views.dollar_kursi_json, name="dollar_kursi"),

    path("xarajat/qoshish/", views.xarajat_qoshish, name="xarajat_qoshish"),
    path("xarajat/<int:pk>/tahrirlash/", views.xarajat_tahrirlash, name="xarajat_tahrirlash"),
    path("xarajat/<int:pk>/ochirish/", views.xarajat_ochirish, name="xarajat_ochirish"),

    path("avans/qoshish/", views.avans_qoshish, name="avans_qoshish"),
    path("avans/<int:pk>/tahrirlash/", views.avans_tahrirlash, name="avans_tahrirlash"),
    path("avans/<int:pk>/ochirish/", views.avans_ochirish, name="avans_ochirish"),

    path("profil/", views.profil, name="profil"),
    path("sozlamalar/", views.sozlamalar, name="sozlamalar"),
    path("kategoriya/<int:pk>/ochirish/", views.kategoriya_ochirish, name="kategoriya_ochirish"),

    path("excel/", views.excel_export, name="excel_export_all"),
    path("excel/obyekt/<int:pk>/", views.excel_export, name="excel_export_obyekt"),
    path("pdf/obyekt/<int:pk>/", views.pdf_export, name="pdf_export_obyekt"),
    path("obyekt/<int:pk>/ochirish/", views.obyekt_ochirish, name="obyekt_ochirish"),
]
