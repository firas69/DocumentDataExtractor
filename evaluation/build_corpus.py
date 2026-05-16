"""Render fictional invoices from the source ledger. Never reads extractor output."""
from hashlib import sha256
import json
from pathlib import Path

from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parent
PATHS = ["invoice.invoice_number", "invoice.invoice_date", "supplier.name", "amounts.currency",
         "amounts.subtotal", "amounts.tax", "amounts.total"]
LAYOUTS = {
    "fr": (["ATELIER DES EMBRUNS", "Bordereau de facturation"],
           ["Réf. facture", "Date d'émission", "Fournisseur", "Devise", "Montant HT", "TVA", "Net à payer"],
           "Embruns SARL", "EUR"),
    "en": (["COPPER FERN STUDIO", "Commercial billing advice"],
           ["Billing reference", "Issued on", "Issued by", "Settlement currency", "Goods value", "Sales levy", "Balance payable"],
           "Copper Fern Ltd", "USD"),
}
# Explicit source ledger amounts, in order: net, tax, due.
LEDGER = [("800.00", "160.00", "960.00"), ("500.00", "100.00", "600.00"),
          ("1000.00", "200.00", "1200.00"), ("30.25", "6.05", "36.30"),
          ("83.50", "16.70", "100.20"), ("14.00", "2.80", "16.80"),
          ("765.30", "153.06", "918.36"), ("49.95", "9.99", "59.94")]


def render(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    page = Canvas(str(path), pagesize=(600, 660), invariant=True)
    page.setTitle("Synthetic billing document")
    for i, line in enumerate(lines):
        page.setFont("Helvetica-Bold" if i < 2 else "Helvetica", 19 if i == 0 else 13)
        page.drawString(45, 600 - 34 * i, line)
    page.showPage()
    page.save()


def build():
    manifest = []
    def add(name, split, layout, state, lines, expected=None, issue=None):
        path = ROOT / "corpus" / split / (name + ".pdf")
        if issue == "corrupt":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"%PDF-incomplete")
        else:
            render(path, lines)
        manifest.append(dict(file=path.relative_to(ROOT).as_posix(), sha256=sha256(path.read_bytes()).hexdigest(),
                             split=split, layout=layout, state=state, fields=expected or {}, issue=issue))

    for lang, (anchors, labels, vendor, code) in LAYOUTS.items():
        for i, amounts in enumerate(LEDGER):
            serial = [701, 700, 702, 704, 705, 706, 707, 708][i]
            number = ("INV-" if lang == "fr" else "CF-") + str(serial)
            date = f"2026-05-{12+i:02}"
            fields = dict(zip(PATHS, [number, date, vendor, code] +
                              [dict(amount=a, currency=code) for a in amounts], strict=True))
            printed = [number, date, vendor, code] + [a.replace(".", ",") if lang == "fr" else a for a in amounts]
            lines = [*anchors, *[f"{label}: {value}" for label, value in zip(labels, printed)]]
            add(number, "development" if i < 2 else "valid", lang, "valid", lines, fields)
            if lang == "fr" and i == 2:
                for suffix, replacement, index, issue in [
                    ("INV-703", "Net à payer: 1250,00", -1, "numeric_inconsistency"),
                    ("missing", "Net à payer:", -1, "required_missing"),
                    ("date", "Date d'émission: 04/05/26", 3, "invalid_value"),
                    ("mixed", "Net à payer: USD 1200,00", -1, "invalid_value")]:
                    bad = lines.copy()
                    bad[2] = f"Réf. facture: {suffix}"
                    bad[index] = replacement
                    add(suffix, "edge", lang, "blocked", bad, issue=issue)
                add("competing", "edge", None, "ambiguous", lines + LAYOUTS["en"][0])
    add("unrelated", "edge", None, "unknown", ["Maintenance schedule", "Inspect workshop doors"])
    add("other-layout", "edge", None, "unknown", ["Receipt slip", "Paid today: 40"])
    add("blank", "edge", None, "unsupported", [])
    add("corrupt", "edge", None, "unsupported", [], issue="corrupt")
    add("one-anchor", "development", None, "unknown", ["ATELIER DES EMBRUNS", "Delivery note"])
    payload = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    (ROOT / "manifest.json").write_bytes(payload.replace("\n", "\r\n").encode("utf8"))


if __name__ == "__main__":
    build()
