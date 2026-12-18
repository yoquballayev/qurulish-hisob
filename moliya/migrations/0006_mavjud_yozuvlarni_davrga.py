from django.db import migrations
from django.db.models import Min


def davr_yaratish(apps, schema_editor):
    """Har bir mavjud obyekt uchun "1-davr" ochib, eski yozuvlarni unga biriktiradi."""
    Obyekt = apps.get_model("moliya", "Obyekt")
    HisobDavri = apps.get_model("moliya", "HisobDavri")
    Avans = apps.get_model("moliya", "Avans")
    Xarajat = apps.get_model("moliya", "Xarajat")

    for obyekt in Obyekt.objects.all():
        sanalar = [obyekt.yaratilgan_sana.date()]
        for model in (Avans, Xarajat):
            eng_erta = model.objects.filter(obyekt=obyekt).aggregate(s=Min("sana"))["s"]
            if eng_erta:
                sanalar.append(eng_erta)
        davr = HisobDavri.objects.create(obyekt=obyekt, raqam=1, boshlangan=min(sanalar))
        Avans.objects.filter(obyekt=obyekt, davr__isnull=True).update(davr=davr)
        Xarajat.objects.filter(obyekt=obyekt, davr__isnull=True).update(davr=davr)


def ortga(apps, schema_editor):
    Avans = apps.get_model("moliya", "Avans")
    Xarajat = apps.get_model("moliya", "Xarajat")
    HisobDavri = apps.get_model("moliya", "HisobDavri")
    Avans.objects.update(davr=None)
    Xarajat.objects.update(davr=None)
    HisobDavri.objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("moliya", "0005_hisob_davri"),
    ]

    operations = [
        migrations.RunPython(davr_yaratish, ortga),
    ]
