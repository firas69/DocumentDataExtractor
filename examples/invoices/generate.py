"""Render the fictional sample invoices. ReportLab records the actual PDF creation time."""
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

HERE = Path(__file__).resolve().parent
ISSUED = "2026-12-14"  # Printed date of these fictional transactions.


def render(path, headings, lines, style):
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf = Canvas(str(path), pagesize=A4)
    pdf.setTitle(f"{headings[0]} | {headings[1]}")
    pdf.setAuthor(headings[0])
    width, height = A4
    french = style == "fr"
    accent = {"en": "#204C59", "fr": "#7D3443", "other": "#484463"}[style]
    left = 78 if french else 50
    pdf.setFillColor(HexColor(accent))
    if french:
        pdf.rect(0, 0, 23, height, stroke=0, fill=1)
        pdf.setFont("Times-Bold", 32)
    else:
        pdf.rect(0, height - 155, width, 155, stroke=0, fill=1)
        pdf.setFillColor(HexColor("#FFFFFF"))
        pdf.setFont("Helvetica-Bold", 28)
    pdf.drawString(left, height - 75, headings[0])
    pdf.setFont("Times-Italic" if french else "Helvetica", 17)
    pdf.drawString(left, height - 110, headings[1])
    y = height - 204
    for index, (label, value) in enumerate(lines):
        last = index == len(lines) - 1
        pdf.setStrokeColor(HexColor(accent if last else "#CFD6D3"))
        pdf.line(left, y + 20, width - 52, y + 20)
        pdf.setFillColor(HexColor(accent if last else "#273138"))
        pdf.setFont("Helvetica-Bold" if last else "Helvetica", 15 if last else 12)
        pdf.drawString(left, y, f"{label}: {value}")
        y -= 51 if french else 44
    pdf.setFillColor(HexColor("#516061"))
    pdf.setFont("Helvetica", 10)
    pdf.drawString(left, 48, "Spécimen fictif" if french else "Fictional sample")
    pdf.showPage()
    pdf.save()


def english(path, ref, subtotal, tax, shipping, total):
    render(HERE / path, ("Brindle Orbit Press", "Print services invoice"), [
        ("Invoice code", ref), ("Issue date", ISSUED), ("Billed by", "Brindle Orbit Press Ltd."),
        ("Currency", "USD"), ("Print services", subtotal), ("Sales tax", tax),
        ("Freight", shipping), ("Amount payable", total),
    ], "en")


def french(path, ref, subtotal, tax, discount, total):
    lines = [("Émetteur", "Papier Brumelune SARL"), ("Date de facture", ISSUED)]
    if ref is not None:
        lines.append(("Numéro de pièce", ref))
    lines.extend([("Monnaie", "EUR"), ("Montant HT", subtotal), ("TVA", tax),
                  ("Remise", discount), ("Net à régler", total)])
    render(HERE / path, ("Papier Brumelune", "Facture de reliure"), lines, "fr")


if __name__ == "__main__":
    english("authoring/press.pdf", "BOP-401", "80.00", "6.40", "4.00", "90.40")
    english("incoming/press-valid.pdf", "BOP-402", "125.00", "10.00", "6.50", "141.50")
    english("incoming/press-mismatch.pdf", "BOP-403", "200.00", "16.00", "5.00", "231.00")
    french("authoring/reliure.pdf", "PBL-811", "100,00", "20,00", "8,00", "112,00")
    french("incoming/reliure-valid.pdf", "PBL-812", "160,00", "32,00", "12,00", "180,00")
    french("incoming/reliure-missing.pdf", None, "50,00", "10,00", "2,00", "58,00")
    render(HERE / "incoming/unknown.pdf", ("Kiteglass Loom", "Weaving account"), [
        ("Ticket", "KGL-097"), ("Issued", ISSUED), ("Weaver", "Kiteglass Loom Collective"),
        ("Settlement currency", "USD"), ("Loom hire", "32.00"), ("Due", "32.00"),
    ], "other")
