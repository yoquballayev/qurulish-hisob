from decimal import Decimal
from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.utils import timezone


class Kategoriya(models.Model):
    nomi = models.CharField(max_length=150, unique=True, verbose_name="Kategoriya nomi")

    class Meta:
        verbose_name = "Kategoriya"
        verbose_name_plural = "Kategoriyalar"
        ordering = ["nomi"]

    def __str__(self):
        return self.nomi


class Obyekt(models.Model):
    nomi = models.CharField(max_length=255, verbose_name="Obyekt nomi")
    faolmi = models.BooleanField(default=True, verbose_name="Faolmi")
    yaratilgan_sana = models.DateTimeField(auto_now_add=True, verbose_name="Qo‘shilgan sana")

    class Meta:
        verbose_name = "Obyekt"
        verbose_name_plural = "Obyektlar"
        ordering = ["-faolmi", "-yaratilgan_sana"]

    def __str__(self):
        return self.nomi

    @property
    def jami_avans(self):
        return self.avanslar.aggregate(jami=Sum("summa_uzs"))["jami"] or Decimal("0")

    @property
    def jami_xarajat(self):
        return self.xarajatlar.aggregate(jami=Sum("jami_uzs"))["jami"] or Decimal("0")

    @property
    def qoldiq(self):
        return self.jami_avans - self.jami_xarajat


class Avans(models.Model):
    VALYUTA_TANLOVI = (
        ("UZS", "So‘m (UZS)"),
        ("USD", "Dollar ($)"),
    )

    obyekt = models.ForeignKey(
        Obyekt, on_delete=models.CASCADE, related_name="avanslar", verbose_name="Obyekt"
    )
    sana = models.DateField(default=timezone.localdate, verbose_name="Sana")
    summa = models.DecimalField(max_digits=18, decimal_places=2, verbose_name="Summa")
    valyuta = models.CharField(
        max_length=3, choices=VALYUTA_TANLOVI, default="UZS", verbose_name="Valyuta"
    )
    kurs = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("1"), verbose_name="Kurs"
    )
    summa_uzs = models.DecimalField(
        max_digits=20, decimal_places=2, default=Decimal("0"), editable=False, verbose_name="Summa (so‘m)"
    )
    izoh = models.CharField(max_length=255, blank=True, verbose_name="Izoh")
    kiritgan_xodim = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Kiritgan xodim",
    )
    yaratilgan_sana = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Avans"
        verbose_name_plural = "Avanslar"
        ordering = ["-sana", "-id"]

    def save(self, *args, **kwargs):
        if self.valyuta == "USD":
            self.summa_uzs = self.summa * self.kurs
        else:
            self.kurs = Decimal("1")
            self.summa_uzs = self.summa
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.obyekt.nomi} — {self.summa} {self.valyuta}"


class Xarajat(models.Model):
    BIRLIK_TANLOVI = (
        ("dona", "Dona"),
        ("kg", "Kg"),
        ("qop", "Qop"),
        ("metr", "Metr"),
        ("m2", "m²"),
        ("m3", "m³"),
        ("litr", "Litr"),
        ("kun", "Kun"),
        ("xizmat", "Xizmat"),
    )

    obyekt = models.ForeignKey(
        Obyekt, on_delete=models.CASCADE, related_name="xarajatlar", verbose_name="Obyekt"
    )
    kategoriya = models.ForeignKey(
        Kategoriya,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="xarajatlar",
        verbose_name="Kategoriya",
    )
    sana = models.DateField(default=timezone.localdate, verbose_name="Sana")
    mahsulot_nomi = models.CharField(max_length=255, verbose_name="Mahsulot / Xizmat")
    miqdor = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("1"), verbose_name="Miqdor"
    )
    birlik = models.CharField(
        max_length=20, choices=BIRLIK_TANLOVI, default="dona", verbose_name="Birlik"
    )
    dona_narxi = models.DecimalField(max_digits=18, decimal_places=2, verbose_name="Narxi (so‘m)")
    jami_uzs = models.DecimalField(
        max_digits=20, decimal_places=2, default=Decimal("0"), editable=False, verbose_name="Jami (so‘m)"
    )
    izoh = models.CharField(max_length=255, blank=True, verbose_name="Izoh")
    kiritgan_xodim = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Kiritgan xodim",
    )
    yaratilgan_sana = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Xarajat"
        verbose_name_plural = "Xarajatlar"
        ordering = ["-sana", "-id"]

    def save(self, *args, **kwargs):
        self.jami_uzs = self.miqdor * self.dona_narxi
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.mahsulot_nomi} ({self.obyekt.nomi})"
