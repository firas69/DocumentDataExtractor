from pathlib import Path

from normalizer import normalize_pdf_file


def test_text_pdf_preserves_numbered_lines_and_accents():
    pdf = Path(__file__).resolve().parents[1] / "examples/invoices/incoming/reliure-valid.pdf"
    doc = normalize_pdf_file(pdf)
    assert doc["document_id"] == "reliure-valid"
    page, = doc["pages"]
    assert page["page_number"] == 1
    assert page["lines"][4] == {"line_number": 5, "text": "Numéro de pièce: PBL-812", "page_number": 1}
    assert "Net à régler: 180,00" in doc["full_text"]
