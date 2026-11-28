"""Builds Team Latent's three fictitious demo letters for Daniela Rüegg (PDF plus a phone-photo JPEG).

    python src/backend/scripts/make_demo_letters.py

Needs reportlab, PyMuPDF (fitz) and Pillow. Writes to src/backend/app/sample_docs/daniela/.
Every amount, IBAN, payee name and date matches Daniela's demo CSVs (see app/sample_docs/README.md).
"""

from __future__ import annotations

import io
import math
import random
from pathlib import Path

import fitz
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

OUT = Path(__file__).resolve().parents[1] / "app" / "sample_docs" / "daniela"
W, H = A4
LEFT, RIGHT = 22 * mm, W - 20 * mm
GREY = colors.HexColor("#555555")
NOTE = "Musterdokument mit fiktiven Daten – Team Latent, Hack Apertus 2026"
RECIPIENT = ["Frau", "Daniela Rüegg", "Zürcherstrasse 214", "8406 Winterthur"]


def wrap(
    c: canvas.Canvas, text: str, font: str, size: float, width: float
) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if c.stringWidth(trial, font, size) <= width:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


class Letter:
    def __init__(self, path: Path, title: str, accent: str):
        self.c = canvas.Canvas(str(path), pagesize=A4)
        self.c.setTitle(title)
        self.c.setAuthor("Team Latent – Hack Apertus 2026")
        self.c.setSubject(NOTE)
        self.accent = colors.HexColor(accent)
        self.y = H - 20 * mm

    def head(self, name: str, sub: str, contact: list[str]) -> None:
        c = self.c
        c.setFillColor(self.accent)
        c.rect(LEFT, H - 26 * mm, 2.2 * mm, 12 * mm, stroke=0, fill=1)
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 16)
        c.drawString(LEFT + 5 * mm, H - 19 * mm, name)
        c.setFont("Helvetica", 9.5)
        c.setFillColor(GREY)
        c.drawString(LEFT + 5 * mm, H - 24.5 * mm, sub)
        y = H - 16 * mm
        c.setFont("Helvetica", 8.5)
        for line in contact:
            c.drawRightString(RIGHT, y, line)
            y -= 4.2 * mm
        c.setFillColor(colors.black)
        c.setFont("Helvetica", 10.5)
        y = H - 50 * mm
        for line in RECIPIENT:
            c.drawString(122 * mm, y, line)
            y -= 5 * mm
        self.y = H - 80 * mm

    def text(
        self,
        s: str,
        size: float = 10,
        bold: bool = False,
        gap: float = 2.2,
        indent: float = 0,
    ) -> None:
        font = "Helvetica-Bold" if bold else "Helvetica"
        self.c.setFont(font, size)
        for line in wrap(self.c, s, font, size, RIGHT - LEFT - indent):
            self.c.drawString(LEFT + indent, self.y, line)
            self.y -= size * 0.43 * mm + 1.4 * mm
        self.y -= gap * mm

    def rich(self, label: str, s: str, size: float = 10) -> None:
        c = self.c
        words = [(w, True) for w in label.split()] + [(w, False) for w in s.split()]
        line: list[tuple[str, bool]] = []

        def width(ws):
            return sum(
                c.stringWidth(w + " ", "Helvetica-Bold" if b else "Helvetica", size)
                for w, b in ws
            )

        rows = []
        for w in words:
            if width(line + [w]) > RIGHT - LEFT:
                rows.append(line)
                line = []
            line.append(w)
        rows.append(line)
        for row in rows:
            x = LEFT
            for w, b in row:
                font = "Helvetica-Bold" if b else "Helvetica"
                c.setFont(font, size)
                c.drawString(x, self.y, w)
                x += c.stringWidth(w + " ", font, size)
            self.y -= size * 0.43 * mm + 1.4 * mm
        self.y -= 2.2 * mm

    def table(self, header: list[str], rows: list[list[str]], cols: list[float], total: list[str] | None = None, right: int = 2) -> None:
        """Columns in mm; the last `right` columns are right-aligned amounts, the others wrap."""
        c = self.c
        n = len(cols)
        xs = [LEFT]
        for w in cols[:-1]:
            xs.append(xs[-1] + w * mm)

        def put(i, s, y, font, size):
            c.setFont(font, size)
            if i >= n - right:
                c.drawRightString(xs[i] + cols[i] * mm - 1.5 * mm, y, s)
            else:
                c.drawString(xs[i] + 1 * mm, y, s)

        c.setFillColor(self.accent)
        for i, h in enumerate(header):
            put(i, h, self.y, "Helvetica-Bold", 9.5)
        c.setFillColor(colors.black)
        self.y -= 2 * mm
        c.setStrokeColor(self.accent)
        c.setLineWidth(0.8)
        c.line(LEFT, self.y, RIGHT, self.y)
        self.y -= 5 * mm
        for row in rows:
            cells = [
                wrap(c, s, "Helvetica", 9.5, cols[i] * mm - 3 * mm) if i < n - right else [s]
                for i, s in enumerate(row)
            ]
            height = max(len(x) for x in cells)
            for i, lines in enumerate(cells):
                for k, line in enumerate(lines):
                    put(i, line, self.y - k * 4.4 * mm, "Helvetica", 9.5)
            self.y -= height * 4.4 * mm + 1.6 * mm
        if total:
            c.setStrokeColor(colors.black)
            c.setLineWidth(0.9)
            c.line(LEFT, self.y + 3.2 * mm, RIGHT, self.y + 3.2 * mm)
            put(0, total[0], self.y - 1 * mm, "Helvetica-Bold", 9.8)
            for k, s in enumerate(total[1:]):
                put(n - (len(total) - 1) + k, s, self.y - 1 * mm, "Helvetica-Bold", 9.8)
            self.y -= 5 * mm
            c.setStrokeColor(colors.HexColor("#bbbbbb"))
            c.setLineWidth(0.5)
            c.line(LEFT, self.y + 1.5 * mm, RIGHT, self.y + 1.5 * mm)
        self.y -= 4 * mm

    def foot(self, left: str) -> None:
        c = self.c
        c.setStrokeColor(self.accent)
        c.setLineWidth(0.6)
        c.line(LEFT, 17 * mm, RIGHT, 17 * mm)
        c.setFont("Helvetica", 8)
        c.setFillColor(GREY)
        c.drawString(LEFT, 13 * mm, left)
        c.drawRightString(RIGHT, 13 * mm, "Seite 1")
        c.setFont("Helvetica-Oblique", 7.5)
        c.setFillColor(colors.HexColor("#999999"))
        c.drawCentredString(W / 2, 8.5 * mm, NOTE)
        c.setFillColor(colors.black)

    def save(self) -> None:
        self.c.showPage()
        self.c.save()


def rf_reference(base: str) -> str:
    """ISO 11649 creditor reference (RF + check digits + base), grouped by four."""
    num = int(base + "2715" + "00")
    check = 98 - num % 97
    ref = f"RF{check:02d}{base}"
    return " ".join(ref[i : i + 4] for i in range(0, len(ref), 4))




def assura(path: Path) -> None:
    L = Letter(path, "Prämien 2027 Assura Daniela Rueegg", "#2f6f9f")
    L.head(
        "Assura-Basis SA",
        "Obligatorische Krankenpflegeversicherung · Kundendienst Deutschschweiz",
        [
            "Assura-Basis SA",
            "Kundendienst Deutschschweiz",
            "Postfach",
            "1009 Pully",
            "T +41 21 555 40 40",
            "kundendienst@assura.example",
        ],
    )
    L.text("Pully, 22. Oktober 2026", gap=5)
    L.text(
        "Ihre Prämien 2027 – Versicherungspolice Grundversicherung",
        size=15,
        bold=True,
        gap=1.5,
    )
    L.text(
        "Versichertennummer 718.402.556 · Prämienregion ZH Region 2 · Gültig ab 01.01.2027 · Zahlungsweise monatlich, per eBill",
        size=9.5,
        gap=4,
    )
    L.text("Sehr geehrte Frau Rüegg", gap=3)
    L.text(
        "Mit diesem Schreiben erhalten Sie Ihre Versicherungspolice 2027 für die obligatorische Grundversicherung (OKP) "
        "von Ihnen und Ihrer Tochter Lina. Die Prämien 2027 wurden vom Bundesamt für Gesundheit genehmigt. Weil die "
        "Gesundheitskosten im Kanton Zürich weiter steigen, erhöhen sich auch Ihre Prämien. Ihre Gesamtprämie erhöht "
        "sich um CHF 18.20 pro Monat."
    )
    L.table(
        ["Versicherte Person", "Versicherung", "Prämie 2026", "Prämie 2027"],
        [
            [
                "Rüegg Daniela, 08.02.1992",
                "Grundversicherung (OKP) nach KVG, Hausarztmodell, Franchise CHF 1'500, ohne Unfalldeckung",
                "398.20",
                "416.10",
            ],
            [
                "Rüegg Lina, 12.05.2020",
                "Grundversicherung (OKP) nach KVG, Hausarztmodell, Franchise CHF 0, mit Unfalldeckung",
                "108.20",
                "108.50",
            ],
            ["Prämienverbilligung Kanton Zürich", "", "-235.00", "-235.00"],
        ],
        [46, 76, 27, 27],
        total=["Total Monatsprämie", "271.40", "289.60"],
    )
    L.text(
        "Die Prämienverbilligung 2027 ist mit dem Betrag berücksichtigt, den uns der Kanton Zürich gemeldet hat. Ändert "
        "der Kanton den Betrag, erhalten Sie eine neue Abrechnung.",
        size=9,
        gap=3,
    )
    L.rich(
        "Was müssen Sie tun?",
        "Wenn Sie bei uns versichert bleiben, müssen Sie nichts tun. Die Prämie für Januar 2027 von CHF 289.60 erhalten "
        "Sie wie bisher per eBill, fällig am 23.12.2026.",
    )
    L.rich(
        "Wechsel des Versicherers:",
        "Sie können die Grundversicherung bis 30.11.2026 auf den 31.12.2026 kündigen. Ihre Kündigung muss spätestens am "
        "30.11.2026 bei uns eintreffen. Ohne Kündigung bleiben Sie und Lina ab 01.01.2027 zu den neuen Prämien bei uns "
        "versichert.",
    )
    L.text("Freundliche Grüsse", gap=0.5)
    L.text("Assura-Basis SA, Kundendienst Deutschschweiz")
    L.foot("Assura-Basis SA · Police 2027 · Vers.-Nr. 718.402.556")
    L.save()




HORT_IBAN = "CH71 0630 0000 0003 3465 8"
HORT_REF = rf_reference("2026120441707")


def hort(path: Path) -> None:
    L = Letter(path, "Rechnung Hort Dezember 2026 Daniela Rueegg", "#a3262a")
    L.head(
        "Stadt Winterthur",
        "Betreuung Schule · Hort und Mittagstisch",
        [
            "Stadt Winterthur",
            "Betreuung Schule",
            "Postfach",
            "8403 Winterthur",
            "T +41 52 555 61 61",
            "betreuung.schule@winterthur.example",
        ],
    )
    L.text("Winterthur, 24. November 2026", gap=5)
    L.text("Rechnung Betreuungsbeiträge Dezember 2026", size=15, bold=True, gap=1.5)
    L.text(
        "Rechnung Nr. BS-2026-12-04417 · Kind: Lina Rüegg, geb. 12.05.2020, 1. Klasse · Standort Hort Töss",
        size=9.5,
        gap=4,
    )
    L.text("Sehr geehrte Frau Rüegg", gap=3)
    L.text(
        "Für die Betreuung von Lina im Hort und am Mittagstisch stellen wir Ihnen folgende Beiträge in Rechnung:"
    )
    L.table(
        ["Leistung", "Periode", "Betrag CHF"],
        [
            [
                "Mittagstisch inkl. Verpflegung, 3 Tage pro Woche (Mo, Di, Do)",
                "01.12.2026 – 31.12.2026",
                "156.00",
            ],
            [
                "Nachmittagsbetreuung bis 18.00 Uhr, 2 Tage pro Woche (Mo, Do)",
                "01.12.2026 – 31.12.2026",
                "192.00",
            ],
        ],
        [104, 46, 26],
        total=["Total Rechnungsbetrag", "348.00"],
        right=1,
    )
    L.text(
        "Bitte bezahlen Sie den Betrag von CHF 348.00 bis 10.12.2026 mit dem untenstehenden Zahlteil.",
        gap=3,
    )
    L.rich(
        "Monatsbeitrag:",
        "Seit Beginn des Schuljahres 2026/27 besucht Lina die 1. Klasse und den Mittagstisch an 3 statt 2 Tagen. Der "
        "Monatsbeitrag beträgt deshalb seit August 2026 CHF 348.00 (bis Juli 2026: CHF 312.00).",
        size=9.5,
    )
    L.rich(
        "Tarifreduktion:",
        "Ihr Beitrag ist nach Tarifstufe 3 berechnet (Einkommen gemäss Steuerveranlagung 2024). Ist Ihr Einkommen "
        "gesunken, können Sie eine Tarifreduktion beantragen; Anträge bis 15.01.2027 gelten ab Februar 2027.",
        size=9.5,
    )
    L.text("Freundliche Grüsse", gap=0.5)
    L.text("Stadt Winterthur, Betreuung Schule", gap=1)
    c = L.c
    top = min(L.y + 1 * mm, 92 * mm)
    assert top > 80 * mm, "payment part would overlap the footer"
    c.setDash(2, 2)
    c.setStrokeColor(GREY)
    c.line(LEFT - 4 * mm, top, RIGHT + 4 * mm, top)
    c.setDash()
    y = top - 7 * mm

    def block(x, y, rows):
        for label, lines in rows:
            c.setFont("Helvetica-Bold", 9)
            c.drawString(x, y, label)
            y -= 4.3 * mm
            c.setFont("Helvetica", 9)
            for line in lines:
                c.drawString(x, y, line)
                y -= 4.3 * mm
            y -= 2 * mm
        return y

    c.setFont("Helvetica-Bold", 11)
    c.drawString(LEFT, y, "Zahlteil")
    block(
        LEFT,
        y - 8 * mm,
        [
            (
                "Konto / Zahlbar an",
                [
                    HORT_IBAN,
                    "Stadt Winterthur, Betreuung Schule",
                    "Postfach",
                    "8403 Winterthur",
                ],
            ),
            ("Referenz", [HORT_REF]),
            (
                "Zahlbar durch",
                ["Daniela Rüegg", "Zürcherstrasse 214", "8406 Winterthur"],
            ),
        ],
    )
    payload = "\r\n".join(
        [
            "SPC",
            "0200",
            "1",
            HORT_IBAN.replace(" ", ""),
            "S",
            "Stadt Winterthur, Betreuung Schule",
            "Postfach",
            "",
            "8403",
            "Winterthur",
            "CH",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "348.00",
            "CHF",
            "S",
            "Daniela Rüegg",
            "Zürcherstrasse",
            "214",
            "8406",
            "Winterthur",
            "CH",
            "SCOR",
            HORT_REF.replace(" ", ""),
            "Hort und Mittagstisch Dezember 2026",
            "EPD",
        ]
    )
    widget = qr.QrCodeWidget(payload, barLevel="M")
    b = widget.getBounds()
    size = 46 * mm
    d = Drawing(
        size, size, transform=[size / (b[2] - b[0]), 0, 0, size / (b[3] - b[1]), 0, 0]
    )
    d.add(widget)
    renderPDF.draw(d, c, 92 * mm, y - 54 * mm)
    block(
        147 * mm,
        y - 8 * mm,
        [
            ("Währung", ["CHF"]),
            ("Betrag", ["348.00"]),
            (
                "Zusätzliche Informationen",
                [
                    "Hort und Mittagstisch",
                    "Dezember 2026,",
                    "Rechnung BS-2026-12-04417",
                ],
            ),
        ],
    )
    L.foot("Stadt Winterthur, Betreuung Schule · Rechnung BS-2026-12-04417")
    L.save()




def talgut(path: Path) -> None:
    L = Letter(path, "Mietzinsanpassung Talgut Daniela Rueegg", "#3d7a4a")
    L.head(
        "Wohnbaugenossenschaft Talgut",
        "Geschäftsstelle · Vermietung und Verwaltung",
        [
            "Wohnbaugenossenschaft Talgut",
            "Geschäftsstelle",
            "Postfach",
            "8406 Winterthur",
            "T +41 52 555 82 14",
            "verwaltung@wbg-talgut.example",
        ],
    )
    L.text("Winterthur, 16. November 2026", gap=5)
    L.text("Mietzinsanpassung per 01.04.2027", size=15, bold=True, gap=0.5)
    L.text(
        "Senkung des hypothekarischen Referenzzinssatzes", size=11, bold=True, gap=1.5
    )
    L.text(
        "Mietobjekt: 3-Zimmer-Wohnung, 2. OG, Zürcherstrasse 214, 8406 Winterthur · Mietobjekt-Nr. 214-2.1 · Mieterin: Daniela Rüegg",
        size=9.5,
        gap=4,
    )
    L.text("Sehr geehrte Frau Rüegg", gap=3)
    L.text(
        "Der hypothekarische Referenzzinssatz ist am 01.09.2026 von 1.25 % auf 1.00 % gesunken. Als Genossenschaft geben "
        "wir diese Senkung an unsere Mieterinnen und Mieter weiter. Eine Senkung um 0.25 Prozentpunkte ergibt bei einem "
        "Referenzzinssatz unter 5 % eine Reduktion des Nettomietzinses um 2.91 % (Art. 13 VMWG). Ihr Mietzins sinkt "
        "deshalb per 01.04.2027 um CHF 42.50 pro Monat."
    )
    L.table(
        ["Position", "", "bisher", "neu ab 01.04.2027"],
        [
            ["Nettomietzins", "", "1'460.00", "1'417.50"],
            [
                "Akontozahlung Nebenkosten (Heizung, Warmwasser, Allgemeinstrom)",
                "",
                "180.00",
                "180.00",
            ],
        ],
        [100, 6, 32, 38],
        total=["Total Bruttomietzins pro Monat", "1'640.00", "1'597.50"],
    )
    L.text(
        "Grundlage: Referenzzinssatz 1.00 % (bisher 1.25 %). Teuerung und übrige Kosten verrechnen wir nicht.",
        size=9,
        gap=3,
    )
    L.rich(
        "Was müssen Sie tun?",
        "Bitte passen Sie Ihren Dauerauftrag an: Die Miete für April 2027 ist Ende März 2027 fällig und beträgt neu CHF "
        "1'597.50. Bis und mit der Miete für März 2027 bleibt der Betrag von CHF 1'640.00 unverändert. Zahlen Sie ab "
        "April weiterhin CHF 1'640.00, schreiben wir die Differenz Ihrem Mieterkonto gut und verrechnen sie mit der "
        "Nebenkostenabrechnung 2027.",
    )
    L.rich(
        "Einwände:",
        "Sind Sie mit der Berechnung nicht einverstanden, melden Sie sich bitte bis 31.12.2026 schriftlich bei der "
        "Geschäftsstelle. Ihre Rechte nach Mietrecht bleiben vorbehalten.",
    )
    L.text(
        "Zahlungsverbindung unverändert: IBAN CH09 0630 0000 0001 6941 9, Wohnbaugenossenschaft Talgut, Vermerk «Miete 3 Zi. Zürcherstrasse 214».",
        size=9.5,
        gap=3,
    )
    L.text("Freundliche Grüsse", gap=0.5)
    L.text("Wohnbaugenossenschaft Talgut, Geschäftsstelle")
    L.foot("Wohnbaugenossenschaft Talgut · Mietzinsanpassung 214-2.1")
    L.save()




def photo(pdf: Path, jpg: Path, seed: int, angle: float) -> None:
    rnd = random.Random(seed)
    page = fitz.open(str(pdf))[0]
    pix = page.get_pixmap(dpi=150)
    doc = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
    pw, ph = doc.size
    pad = int(pw * 0.09)
    bg = Image.new("RGB", (pw + 2 * pad, ph + 2 * pad), (118, 104, 88))
    grain = Image.effect_noise(bg.size, 22).convert("L")
    bg = Image.composite(bg, Image.new("RGB", bg.size, (96, 84, 70)), grain)
    shadow = Image.new("L", bg.size, 0)
    ImageDraw.Draw(shadow).rectangle(
        [pad + 14, pad + 18, pad + pw + 14, pad + ph + 18], fill=150
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    bg = Image.composite(Image.new("RGB", bg.size, (40, 34, 28)), bg, shadow)
    bg.paste(doc, (pad, pad))
    shade = Image.new("L", bg.size, 0)
    dr = ImageDraw.Draw(shade)
    cx, cy = bg.size[0] * rnd.uniform(0.25, 0.45), bg.size[1] * rnd.uniform(0.15, 0.3)
    rmax = math.hypot(*bg.size)
    for i in range(40, 0, -1):
        r = rmax * i / 40
        dr.ellipse([cx - r, cy - r, cx + r, cy + r], fill=int(70 * i / 40))
    shade = shade.filter(ImageFilter.GaussianBlur(40))
    bg = Image.composite(Image.new("RGB", bg.size, (30, 26, 20)), bg, shade)
    bg = bg.rotate(angle, resample=Image.BICUBIC, expand=False, fillcolor=(96, 84, 70))
    w, h = bg.size
    d = int(w * 0.025)
    coeffs = _perspective(
        [(0, 0), (w, 0), (w, h), (0, h)],
        [(d, 0), (w - d // 2, d // 2), (w, h), (0, h - d // 3)],
    )
    bg = bg.transform(
        (w, h), Image.PERSPECTIVE, coeffs, Image.BICUBIC, fillcolor=(96, 84, 70)
    )
    bg = ImageEnhance.Color(bg).enhance(0.92)
    r, g, b = bg.split()
    bg = Image.merge(
        "RGB",
        (
            r.point(lambda v: min(255, int(v * 1.03))),
            g,
            b.point(lambda v: int(v * 0.93)),
        ),
    )
    bg = bg.filter(ImageFilter.GaussianBlur(0.6))
    noise = Image.effect_noise(bg.size, 10).convert("RGB")
    bg = Image.blend(bg, noise, 0.04)
    bg.thumbnail((1700, 2400))
    bg.save(jpg, "JPEG", quality=84)


def _perspective(src, dst):
    import numpy as np

    rows = []
    for (x, y), (u, v) in zip(dst, src):
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y])
    a = np.array(rows, dtype=float)
    b = np.array([c for p in src for c in p], dtype=float)
    return np.linalg.solve(a, b).tolist()


LETTERS = [
    ("Praemien_2027_Assura_Daniela_Rueegg", assura, 11, -1.6),
    ("Rechnung_Hort_Dezember_2026_Daniela_Rueegg", hort, 23, 1.3),
    ("Mietzinsanpassung_Talgut_2027_Daniela_Rueegg", talgut, 37, -0.9),
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for stem, build, seed, angle in LETTERS:
        pdf = OUT / f"{stem}.pdf"
        build(pdf)
        photo(pdf, OUT / f"{stem}.jpg", seed, angle)
        print("wrote", pdf.name, "and", f"{stem}.jpg")


if __name__ == "__main__":
    main()
