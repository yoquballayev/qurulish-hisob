from django.urls import path
from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("obyekt/<int:pk>/", views.obyekt_detail, name="obyekt_detail"),
    path("obyekt-qoshish/", views.obyekt_qoshish, name="obyekt_qoshish"),
    path("obyekt/<int:pk>/holat/", views.obyekt_holat_ozgartir, name="obyekt_holat_ozgartir"),
    path("xarajat-qoshish/", views.xarajat_qoshish, name="xarajat_qoshish"),
    path("avans-qoshish/", views.avans_qoshish, name="avans_qoshish"),
    path("excel/", views.excel_export, name="excel_export_all"),
    path("excel/<int:pk>/", views.excel_export, name="excel_export_obyekt"),
]