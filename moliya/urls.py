from django.urls import path
from . import views

urlpatterns = [
    # Auth
    path("kirish/", views.kirish, name="kirish"),
    path("royxatdan-otish/", views.royxatdan_otish, name="royxatdan_otish"),
    path("chiqish/", views.chiqish, name="chiqish"),

    # Asosiy
    path("", views.dashboard, name="dashboard"),
    path("obyekt/<int:pk>/", views.obyekt_detail, name="obyekt_detail"),
    path("obyekt/qoshish/", views.obyekt_qoshish, name="obyekt_qoshish"),
    path("obyekt/<int:pk>/holat/", views.obyekt_holat_ozgartir, name="obyekt_holat_ozgartir"),
    path("xarajat/qoshish/", views.xarajat_qoshish, name="xarajat_qoshish"),
    path("avans/qoshish/", views.avans_qoshish, name="avans_qoshish"),

    # A'zolar va taklif havolasi
    path("obyekt/<int:pk>/azo-qoshish/", views.azo_qoshish, name="azo_qoshish"),
    path("azo/<int:azo_id>/ruxsat/", views.azo_ruxsat_ozgartir, name="azo_ruxsat_ozgartir"),
    path("azo/<int:azo_id>/ochirish/", views.azo_ochirish, name="azo_ochirish"),
    path("obyekt/<int:pk>/taklif-yaratish/", views.taklif_yaratish, name="taklif_yaratish"),
    path("join/<str:token>/", views.taklif_qabul, name="taklif_qabul"),

    # Excel
    path("excel/", views.excel_export, name="excel_export_all"),
    path("excel/<int:pk>/", views.excel_export, name="excel_export_obyekt"),
    path("profil/", views.profil, name="profil"),
    path("sozlamalar/", views.sozlamalar, name="sozlamalar"),
    path("kategoriya/<int:pk>/ochirish/", views.kategoriya_ochirish, name="kategoriya_ochirish"),
]
