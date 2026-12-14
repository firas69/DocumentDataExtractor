"""Exercise the original PDF and blueprint directly from the preserved Git fixture."""
from pathlib import Path
import subprocess

from classification.invoice_classifier import InvoiceClassifier
from evaluation.historical_catalog import BASELINE, historical_catalog
from extraction_engine import ExtractionEngine
from normalizer import normalize_pdf_bytes

ROOT = Path(__file__).resolve().parents[1]


def test_original_legacy_invoice_has_exactly_five_complete_rows():
    name = "invoice_2_generated_variant.pdf"
    raw = subprocess.check_output(["git", "show", f"{BASELINE}:test_files/pdfs/{name}"], cwd=ROOT)
    document = normalize_pdf_bytes(raw, name)
    route = InvoiceClassifier(historical_catalog()).classify(document, name)
    assert route.blueprint_id == "invoice_novaflow_layout_v1"
    result = ExtractionEngine().extract(document, route.blueprint)["extracted_data"]
    assert result["invoice"]["invoice_number"] == "INV-2026-1047"
    assert result["amounts"]["total"] == {"amount": 5520.75, "currency": "USD"}
    expected = [
        ("AI Model Integration Review", 2, 980, 1960),
        ("Data Pipeline Refactoring Sprint", 5, 320, 1600),
        ("Cloud Monitoring Setup", 1, 750, 750),
        ("API Usage Overage (April)", 12000, 0.03, 360),
        ("Security Patch Deployment", 3, 210, 630),
    ]
    assert result["line_items"] == [
        {"description": name, "quantity": quantity, "unit_price": {"amount": price, "currency": "USD"},
         "line_total": {"amount": total, "currency": "USD"}}
        for name, quantity, price, total in expected
    ]
    assert sum(row["line_total"]["amount"] for row in result["line_items"]) == result["amounts"]["subtotal"]["amount"]
