from decimal import Decimal
from pathlib import Path
import json

import pytest
from blueprint_authoring.legacy import validate_legacy
from classification import InvoiceClassifier, load_blueprints
from extraction_engine import ExtractionEngine
from normalizer import normalize_pdf_file

ROOT = Path(__file__).resolve().parents[1] / "test_files"


@pytest.mark.parametrize("name,index", [("invoice_1", 1), ("invoice_2", 2), ("invoice_3", 3),
                                        ("invoice_2_generated_variant", 2)])
def test_actual_pdf_routes_to_legacy_family(name, index):
    document = normalize_pdf_file(ROOT / "pdfs" / (name + ".pdf"))
    route = InvoiceClassifier(load_blueprints([ROOT / "blueprints"])).classify(document, name)
    assert route.status == "known" and Path(route.blueprint_path).name == f"invoice_{index}_blueprint.json"
    result = ExtractionEngine().extract(document, route.blueprint)
    assert result["metadata"]["tables_extracted"] == 1
    if name == "invoice_2_generated_variant":
        data = result["extracted_data"]
        assert data["invoice"]["invoice_number"] == "INV-2026-1047"
        assert data["amounts"]["total"] == {"amount": 5520.75, "currency": "USD"}
        rows = data["line_items"]
        expected = [("AI Model Integration Review", 2, 980, 1960),
                    ("Data Pipeline Refactoring Sprint", 5, 320, 1600),
                    ("Cloud Monitoring Setup", 1, 750, 750),
                    ("API Usage Overage (April)", 12000, 0.03, 360),
                    ("Security Patch Deployment", 3, 210, 630)]
        for row, (description, quantity, unit, total) in zip(rows, expected, strict=True):
            assert row == dict(description=description, quantity=quantity, unit_price=dict(amount=unit, currency="USD"),
                               line_total=dict(amount=total, currency="USD"))
            assert quantity * Decimal(str(unit)) == Decimal(str(total))
        assert sum(row["line_total"]["amount"] for row in rows) == data["amounts"]["subtotal"]["amount"]


def test_untrusted_legacy_subset():
    config = {"blueprint_id": "local_layout", "fields": [{"name": "reference", "possible_labels": ["Ref"]}]}
    assert validate_legacy(json.dumps(config).encode(), []) == config
    for bad in [dict(config, blueprint_id="../local"), dict(config, fields=[dict(config["fields"][0], validation={"regex":"x"})])]:
        with pytest.raises(ValueError):
            validate_legacy(json.dumps(bad).encode(), [])
