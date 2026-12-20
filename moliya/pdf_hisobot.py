"""PDF hisobot (telefonda Excel ochilmasa ham o'qiladi). Kutubxona: fpdf2."""

from decimal import Decimal
from pathlib import Path

from fpdf import FPDF
from fpdf.fonts import FontFace

SHRIFT_PAPKA = Path(__file__).resolve().parent / "static" / "moliya" / "fonts"

KOK = (30, 41, 59)
YASHIL = (6, 95, 70)
QIZIL = (127, 29, 29)
OLTIN = (122, 90, 45)
OQ = (255, 255, 255)


def pul(qiymat):
    """1250000 -> '1 250 000'."""
    return f"{Decimal(qiymat):,.0f}".replace(",", " ")


def miqdor(qiymat):
    """2.50 -> '2,5', 120.00 -> '120'."""
    return format(Decimal(qiymat).normalize(), "f").replace(".", ",")


def sana(d):
    return d.strftime("%d.%m.%Y")


def ism(user):
    return (user.first_name or user.username) if user else "-"


class Hisobot(FPDF):
    def __init__(self, sarlavha):
        super().__init__(orientation="L", unit="mm", format="A4")  # gorizontal: keng jadval sig'adi
        self.sarlavha_matn = sarlavha
        self.set_auto_page_break(auto=True, margin=15)
        self.add_font("Shrift", "", str(SHRIFT_PAPKA / "DejaVuSans.ttf"))
        self.add_font("Shrift", "B", str(SHRIFT_PAPKA / "DejaVuSans-Bold.ttf"))
        self.set_font("Shrift", size=9)

    def header(self):
        self.set_font("Shrift", "B", 9)
        self.set_text_color(*KOK)
        self.cell(0, 6, f"BOBUR'S PROJECT — {self.sarlavha_matn}", new_x="LMARGIN", new_y="NEXT")
        self.ln(1)

    def footer(self):
        self.set_y(-10)
        self.set_font("Shrift", "", 8)
        self.set_text_color(120, 120, 120)
        self.cell(0, 5, f"{self.page_no()} / {{nb}}", align="C")

    def bolim(self, matn, rang):
        self.set_font("Shrift", "B", 10)
        self.set_fill_color(*rang)
        self.set_text_color(*OQ)
        self.cell(0, 7, f"  {matn}", fill=True, new_x="LMARGIN", new_y="NEXT")
        self.set_text_color(0, 0, 0)

    def jadval(self, sarlavhalar, qatorlar, kengliklar, rang, o_ngga=()):
        """kengliklar - mm; o_ngga - o'ngga tekislanadigan ustunlar (0 dan sanaladi)."""
        self.set_font("Shrift", size=8.5)
        self.set_text_color(0, 0, 0)
        tekislash = tuple("RIGHT" if i in o_ngga else "LEFT" for i in range(len(sarlavhalar)))
        with self.table(
            col_widths=kengliklar,
            text_align=tekislash,
            headings_style=FontFace(emphasis="BOLD", color=OQ, fill_color=rang),
            line_height=5.2,
            cell_fill_color=(248, 248, 246),
            cell_fill_mode="ALL",
            first_row_as_headings=True,
        ) as t:
            t.row(sarlavhalar)
            for q in qatorlar:
                t.row([str(x) for x in q])

    def jami(self, nomi, qiymat, rang=None):
        self.set_font("Shrift", "B", 10)
        if rang:
            self.set_text_color(*rang)
        self.cell(190, 6, nomi, align="R")
        self.cell(0, 6, f"{pul(qiymat)} so‘m", align="R", new_x="LMARGIN", new_y="NEXT")
        self.set_text_color(0, 0, 0)


def pdf_yarat(obyekt, davrlar, avans_korsat):
    """Obyekt va HisobDavri ro'yxatidan PDF baytlarini qaytaradi."""
    pdf = Hisobot(obyekt.nomi)
    pdf.alias_nb_pages()
    pdf.add_page()

    pdf.set_font("Shrift", "B", 14)
    pdf.cell(0, 9, f"Obyekt: {obyekt.nomi}", new_x="LMARGIN", new_y="NEXT")

    loyiha_avans = loyiha_xarajat = Decimal("0")
    for davr in davrlar:
        oxiri = sana(davr.yopilgan) if davr.yopilgan else "hozirgacha"
        pdf.ln(2)
        pdf.bolim(f"{davr.sarlavha}: {sana(davr.boshlangan)} — {oxiri}", OLTIN)
        pdf.ln(2)

        avans_jami = Decimal("0")
        if avans_korsat:
            pdf.bolim("KIRIM (AVANSLAR)", YASHIL)
            qatorlar = []
            for a in davr.avanslar.select_related("kiritgan_xodim").order_by("sana", "id"):
                avans_jami += a.summa_uzs
                qatorlar.append([
                    sana(a.sana), a.valyuta, pul(a.kurs), pul(a.summa),
                    a.izoh or "-", ism(a.kiritgan_xodim), pul(a.summa_uzs),
                ])
            if qatorlar:
                pdf.jadval(
                    ["Sana", "Valyuta", "Kurs", "Asl summa", "Izoh", "Kiritgan", "Summa (so‘m)"],
                    qatorlar, (24, 20, 24, 30, 90, 40, 45), YASHIL, o_ngga=(2, 3, 6),
                )
            else:
                pdf.cell(0, 6, "Avans yo‘q", new_x="LMARGIN", new_y="NEXT")
            pdf.jami("JAMI AVANS:", avans_jami)
            pdf.ln(2)

        pdf.bolim("CHIQIM (XARAJATLAR)", QIZIL)
        xarajat_jami = Decimal("0")
        qatorlar = []
        for x in davr.xarajatlar.select_related("kiritgan_xodim").order_by("sana", "id"):
            xarajat_jami += x.jami_uzs
            qatorlar.append([
                sana(x.sana), x.usta or "-", x.mahsulot_nomi,
                f"{miqdor(x.miqdor)} {x.get_birlik_display().lower()}",
                pul(x.dona_narxi), ism(x.kiritgan_xodim), pul(x.jami_uzs),
            ])
        if qatorlar:
            pdf.jadval(
                ["Sana", "Usta", "Mahsulot / xizmat", "Miqdor", "Narxi (so‘m)", "Kiritgan", "Jami (so‘m)"],
                qatorlar, (24, 36, 80, 28, 32, 35, 42), QIZIL, o_ngga=(4, 6),
            )
        else:
            pdf.cell(0, 6, "Xarajat yo‘q", new_x="LMARGIN", new_y="NEXT")
        pdf.jami("JAMI XARAJAT:", xarajat_jami)

        if avans_korsat:
            qoldiq = avans_jami - xarajat_jami
            pdf.jami(
                "QOLDIQ:" if qoldiq >= 0 else "YETMADI:", qoldiq,
                rang=(4, 120, 87) if qoldiq >= 0 else (185, 28, 28),
            )
        loyiha_avans += avans_jami
        loyiha_xarajat += xarajat_jami

    if len(davrlar) > 1 and avans_korsat:
        pdf.ln(4)
        pdf.bolim("BUTUN LOYIHA BO‘YICHA JAMI", KOK)
        pdf.jami("JAMI AVANS:", loyiha_avans)
        pdf.jami("JAMI XARAJAT:", loyiha_xarajat)
        qoldiq = loyiha_avans - loyiha_xarajat
        pdf.jami(
            "QOLDIQ:" if qoldiq >= 0 else "YETMADI:", qoldiq,
            rang=(4, 120, 87) if qoldiq >= 0 else (185, 28, 28),
        )

    return bytes(pdf.output())