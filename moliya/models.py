from decimal import Decimal
from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.utils import timezone


class Firma(models.Model):
    nomi = models.CharField(max_length=255, verbose_name="Firma nomi")
    telefon = models.CharField(max_length=30, blank=True, verbose_name="Telefon raqami")
    yaratilgan_sana = models.DateTimeField(auto_now_add=True, verbose_name="Qo‘shilgan sana")

    class Meta:
        verbose_name = "Firma"
        verbose_name_plural = "Firmalar"
        ordering = ["-yaratilgan_sana"]

    def __str__(self):
        return self.nomi


class Obyekt(models.Model):
    firma = models.ForeignKey(
        Firma,
        on_delete=models.CASCADE,
        related_name="obyektlar",
        verbose_name="Firma",
    )
    nomi = models.CharField(max_length=255, verbose_name="Obyekt nomi")
    faolmi = models.BooleanField(default=True, verbose_name="Faol obyekt")
    yaratilgan_sana = models.DateTimeField(auto_now_add=True, verbose_name="Yaratilgan sana")

    class Meta:
        verbose_name = "Obyekt"
        verbose_name_plural = "Obyektlar"
        ordering = ["-yaratilgan_sana"]

    def __str__(self):
        return f"{self.nomi} ({self.firma.nomi})"

    @property
    def jami_avans(self):
        natija = self.avanslar.aggregate(jami=Sum("summa_uzs"))["jami"]
        return natija or Decimal("0")

    @property
    def jami_xarajat(self):
        natija = self.xarajatlar.aggregate(jami=Sum("jami_uzs"))["jami"]
        return natija or Decimal("0")

    @property
    def qoldiq(self):
        return self.jami_avans - self.jami_xarajat


class Kategoriya(models.Model):
    nomi = models.CharField(max_length=150, unique=True, verbose_name="Kategoriya nomi")

    class Meta:
        verbose_name = "Kategoriya"
        verbose_name_plural = "Kategoriyalar"
        ordering = ["nomi"]

    def __str__(self):
        return self.nomi


class Avans(models.Model):
    VALYUTA_TANLOVI = [
        ("UZS", "So‘m"),
        ("USD", "Dollar ($)"),
    ]

    obyekt = models.ForeignKey(
        Obyekt,
        on_delete=models.CASCADE,
        related_name="avanslar",
        verbose_name="Obyekt",
    )
    sana = models.DateField(default=timezone.localdate, verbose_name="Sana")
    summa = models.DecimalField(max_digits=15, decimal_places=2, verbose_name="Summa")
    valyuta = models.CharField(
        max_length=3,
        choices=VALYUTA_TANLOVI,
        default="UZS",
        verbose_name="Valyuta",
    )
    kurs = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("1"),
        verbose_name="Dollar kursi (so‘mda)",
    )
    summa_uzs = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        editable=False,
        default=Decimal("0"),
        verbose_name="Jami (so‘mda)",
    )
    izoh = models.TextField(blank=True, verbose_name="Izoh")
    kiritgan_xodim = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Kim kiritdi",
    )
    yaratilgan_sana = models.DateTimeField(auto_now_add=True, verbose_name="Kiritilgan vaqt")

    class Meta:
        verbose_name = "Avans (Kirim)"
        verbose_name_plural = "Avanslar (Kirim)"
        ordering = ["-sana", "-id"]

    def save(self, *args, **kwargs):
        if self.valyuta == "UZS":
            self.kurs = Decimal("1")
        self.summa_uzs = self.summa * self.kurs
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.obyekt.nomi} — {self.summa} {self.valyuta}"


class Xarajat(models.Model):
    BIRLIK_TANLOVI = [
        ("dona", "Dona"),
        ("kg", "Kg"),
        ("m", "Metr"),
        ("list", "List"),
        ("qop", "Qop"),
        ("reys", "Reys"),
        ("xizmat", "Xizmat / Usta haqi"),
    ]

    obyekt = models.ForeignKey(
        Obyekt,
        on_delete=models.CASCADE,
        related_name="xarajatlar",
        verbose_name="Obyekt",
    )
    kategoriya = models.ForeignKey(
        Kategoriya,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Kategoriya",
    )
    sana = models.DateField(default=timezone.localdate, verbose_name="Sana")
    mahsulot_nomi = models.CharField(max_length=255, verbose_name="Mahsulot yoki xizmat nomi")
    miqdor = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("1"),
        verbose_name="Miqdori",
    )
    birlik = models.CharField(
        max_length=20,
        choices=BIRLIK_TANLOVI,
        default="dona",
        verbose_name="O‘lchov birligi",
    )
    dona_narxi = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        verbose_name="Narxi (so‘mda)",
    )
    jami_uzs = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        editable=False,
        default=Decimal("0"),
        verbose_name="Jami summa (so‘mda)",
    )
    chek_rasmi = models.ImageField(
        upload_to="cheklar/%Y/%m/",
        blank=True,
        null=True,
        verbose_name="Chek rasmi",
    )
    izoh = models.TextField(blank=True, verbose_name="Izoh")
    kiritgan_xodim = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Kim kiritdi",
    )
    yaratilgan_sana = models.DateTimeField(auto_now_add=True, verbose_name="Kiritilgan vaqt")

    class Meta:
        verbose_name = "Xarajat (Chiqim)"
        verbose_name_plural = "Xarajatlar (Chiqim)"
        ordering = ["-sana", "-id"]

    def save(self, *args, **kwargs):
        self.jami_uzs = self.miqdor * self.dona_narxi
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.mahsulot_nomi} — {self.jami_uzs} so‘m"