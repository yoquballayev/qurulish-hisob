from datetime import timedelta
from decimal import Decimal
import secrets

from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.utils import timezone


class Kategoriya(models.Model):
    ega = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="kategoriyalar",
        null=True,
        blank=True,
        verbose_name="Egasi",
    )
    nomi = models.CharField(max_length=150, verbose_name="Kategoriya nomi")

    class Meta:
        verbose_name = "Kategoriya"
        verbose_name_plural = "Kategoriyalar"
        ordering = ["nomi"]
        unique_together = ("ega", "nomi")

    def __str__(self):
        return self.nomi


class Obyekt(models.Model):
    ega = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="obyektlar",
        null=True,
        blank=True,
        verbose_name="Egasi",
    )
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

    def joriy_davr(self):
        """Ochiq (joriy) hisob davri. Yo'q bo'lsa, yangisini yaratadi."""
        davr = self.davrlar.filter(yopilgan__isnull=True).order_by("-raqam").first()
        if davr is None:
            oxirgi = self.davrlar.order_by("-raqam").values_list("raqam", flat=True).first() or 0
            davr = HisobDavri.objects.create(obyekt=self, raqam=oxirgi + 1)
        return davr


class HisobDavri(models.Model):
    """Loyiha ichidagi hisob-kitob davri.

    Davr yopilganda yangi davr ochiladi va hisob 0 dan boshlanadi.
    Eski davrlar o'chmaydi: ularni ko'rish va Excelga yuklash mumkin.
    """

    obyekt = models.ForeignKey(
        Obyekt, on_delete=models.CASCADE, related_name="davrlar", verbose_name="Obyekt"
    )
    raqam = models.PositiveIntegerField(default=1, verbose_name="Tartib raqami")
    nomi = models.CharField(max_length=100, blank=True, verbose_name="Nomi")
    boshlangan = models.DateField(default=timezone.localdate, verbose_name="Boshlangan sana")
    yopilgan = models.DateField(null=True, blank=True, verbose_name="Yopilgan sana")
    yopgan = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Yopgan",
    )
    yaratilgan_sana = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Hisob davri"
        verbose_name_plural = "Hisob davrlari"
        ordering = ["obyekt", "raqam"]
        constraints = [
            models.UniqueConstraint(fields=["obyekt", "raqam"], name="davr_obyekt_raqam_unique"),
        ]

    def __str__(self):
        return f"{self.obyekt.nomi} — {self.sarlavha}"

    @property
    def sarlavha(self):
        return self.nomi or f"{self.raqam}-davr"

    @property
    def ochiqmi(self):
        return self.yopilgan is None

    @property
    def jami_avans(self):
        return self.avanslar.aggregate(jami=Sum("summa_uzs"))["jami"] or Decimal("0")

    @property
    def jami_xarajat(self):
        return self.xarajatlar.aggregate(jami=Sum("jami_uzs"))["jami"] or Decimal("0")

    @property
    def qoldiq(self):
        return self.jami_avans - self.jami_xarajat


class ObyektAzosi(models.Model):
    ROL_TANLOVI = (
        ("egasi", "Egasi (Prorab)"),
        ("usta", "Usta / Ishchi"),
        ("klient", "Klient (Buyurtmachi)"),
    )

    obyekt = models.ForeignKey(
        Obyekt, on_delete=models.CASCADE, related_name="azolar", verbose_name="Obyekt"
    )
    foydalanuvchi = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="obyekt_azoliklari",
        verbose_name="Foydalanuvchi",
    )
    rol = models.CharField(max_length=20, choices=ROL_TANLOVI, default="klient", verbose_name="Rol")

    # Ruxsat bayroqchalari
    xarajat_korish = models.BooleanField(default=True, verbose_name="Xarajatlarni ko‘rish")
    avans_korish = models.BooleanField(default=True, verbose_name="Avans va qoldiqni ko‘rish")
    xarajat_qoshish = models.BooleanField(default=False, verbose_name="Xarajat qo‘shish")
    avans_qoshish = models.BooleanField(default=False, verbose_name="Avans qo‘shish")
    tahrirlash = models.BooleanField(default=False, verbose_name="Tahrirlash / O‘chirish")
    excel_yuklash = models.BooleanField(default=True, verbose_name="Excel yuklab olish")

    qoshilgan_sana = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Obyekt a’zosi"
        verbose_name_plural = "Obyekt a’zolari"
        unique_together = ("obyekt", "foydalanuvchi")

    def __str__(self):
        return f"{self.foydalanuvchi} — {self.obyekt.nomi} ({self.get_rol_display()})"

    @classmethod
    def standart_ruxsatlar(cls, rol):
        if rol == "egasi":
            return {
                "xarajat_korish": True,
                "avans_korish": True,
                "xarajat_qoshish": True,
                "avans_qoshish": True,
                "tahrirlash": True,
                "excel_yuklash": True,
            }
        if rol == "usta":
            return {
                "xarajat_korish": True,
                "avans_korish": False,
                "xarajat_qoshish": True,
                "avans_qoshish": False,
                "tahrirlash": False,
                "excel_yuklash": False,
            }
        # klient
        return {
            "xarajat_korish": True,
            "avans_korish": True,
            "xarajat_qoshish": False,
            "avans_qoshish": False,
            "tahrirlash": False,
            "excel_yuklash": True,
        }


def yangi_token():
    return secrets.token_urlsafe(24)


def ertaga_vaqt():
    return timezone.now() + timedelta(hours=24)


class TaklifHavolasi(models.Model):
    obyekt = models.ForeignKey(
        Obyekt, on_delete=models.CASCADE, related_name="takliflar", verbose_name="Obyekt"
    )
    yaratgan = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="Yaratgan"
    )
    token = models.CharField(max_length=64, unique=True, default=yangi_token, editable=False)
    rol = models.CharField(
        max_length=20, choices=ObyektAzosi.ROL_TANLOVI, default="klient", verbose_name="Beriladigan rol"
    )
    ishlatilgan = models.BooleanField(default=False, verbose_name="Ishlatilganmi")
    tugash_vaqti = models.DateTimeField(default=ertaga_vaqt, verbose_name="Amal qilish muddati")
    yaratilgan_sana = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Taklif havolasi"
        verbose_name_plural = "Taklif havolalari"
        ordering = ["-yaratilgan_sana"]

    @property
    def yaroqlimi(self):
        return (not self.ishlatilgan) and (timezone.now() < self.tugash_vaqti)

    def __str__(self):
        return f"{self.obyekt.nomi} ({self.get_rol_display()})"


class Avans(models.Model):
    VALYUTA_TANLOVI = (
        ("UZS", "So‘m (UZS)"),
        ("USD", "Dollar ($)"),
    )

    obyekt = models.ForeignKey(
        Obyekt, on_delete=models.CASCADE, related_name="avanslar", verbose_name="Obyekt"
    )
    davr = models.ForeignKey(
        HisobDavri,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="avanslar",
        verbose_name="Hisob davri",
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
        if not self.davr_id:
            self.davr = self.obyekt.joriy_davr()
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
    davr = models.ForeignKey(
        HisobDavri,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="xarajatlar",
        verbose_name="Hisob davri",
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
    usta = models.CharField(
        max_length=120, blank=True, db_index=True, verbose_name="Usta (kimga to‘landi)",
        help_text="Usta haqi bo‘lsa, pulni olgan ustaning ismi",
    )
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
        if not self.davr_id:
            self.davr = self.obyekt.joriy_davr()
        self.jami_uzs = self.miqdor * self.dona_narxi
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.mahsulot_nomi} ({self.obyekt.nomi})"


class TelegramOTP(models.Model):
    telefon = models.CharField(max_length=20, verbose_name="Telefon raqam")
    telegram_id = models.BigIntegerField(verbose_name="Telegram ID")
    kod = models.CharField(max_length=6, verbose_name="Tasdiqlash kodi")
    ishlatilgan = models.BooleanField(default=False, verbose_name="Ishlatilganmi")
    yaratilgan_sana = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Telegram OTP"
        verbose_name_plural = "Telegram OTP kodlar"
        ordering = ["-yaratilgan_sana"]

    def __str__(self):
        return f"{self.telefon} — {self.kod}"


class AmalLogi(models.Model):
    obyekt = models.ForeignKey(
        Obyekt, on_delete=models.CASCADE, related_name="loglar", verbose_name="Obyekt"
    )
    foydalanuvchi = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Bajaruvchi",
    )
    amal_turi = models.CharField(max_length=30, verbose_name="Amal")
    tavsilot = models.TextField(verbose_name="Tavsilot")
    yaratilgan_sana = models.DateTimeField(auto_now_add=True, verbose_name="Vaqt")

    class Meta:
        verbose_name = "Amal logi"
        verbose_name_plural = "Amal loglari"
        ordering = ["-yaratilgan_sana", "-id"]

    def __str__(self):
        return f"{self.obyekt.nomi} — {self.amal_turi}"
