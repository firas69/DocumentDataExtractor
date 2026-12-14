import json
from pathlib import Path

import pytest

from blueprint_authoring.profile import Configuration, preview
from blueprint_authoring.workflow import Session
from classification import load_blueprints
from normalizer import normalize_pdf_file

ROOT = Path(__file__).resolve().parents[1] / "examples/invoices"


@pytest.fixture
def session():
    return Session(load_blueprints([ROOT / "catalog"]))


@pytest.mark.parametrize("layout", ["press", "reliure"])
def test_installed_blueprint_matches_authoring_preview(layout, session):
    recipe = Configuration.model_validate_json((ROOT / "mappings" / f"{layout}.json").read_bytes())
    doc = normalize_pdf_file(ROOT / "authoring" / f"{layout}.pdf")
    checked = preview(recipe, [doc], session.catalog)
    assert checked.issues == []
    assert checked.blueprint == json.loads((ROOT / "catalog" / f"{layout}.json").read_bytes())
    assert len(session.catalog) == 2


@pytest.mark.parametrize(
    "file,template,ref,supplier,currency,subtotal,tax,charge,adjustment,total,warning",
    [
        ("press-valid", "supplier-brindle-orbit-press", "BOP-402", "Brindle Orbit Press Ltd.",
         "USD", "125.00", "10.00", "shipping", "6.50", "141.50", None),
        ("press-mismatch", "supplier-brindle-orbit-press", "BOP-403", "Brindle Orbit Press Ltd.",
         "USD", "200.00", "16.00", "shipping", "5.00", "231.00",
         ("numeric_inconsistency", None, "Printed USD 231.00, expected USD 221.00.")),
        ("reliure-valid", "supplier-papier-brumelune", "PBL-812", "Papier Brumelune SARL",
         "EUR", "160.00", "32.00", "discount", "12.00", "180.00", None),
        ("reliure-missing", "supplier-papier-brumelune", None, "Papier Brumelune SARL",
         "EUR", "50.00", "10.00", "discount", "2.00", "58.00",
         ("required_missing", "invoice.invoice_number", "Required field 'invoice.invoice_number' was not extracted")),
    ],
)
def test_incoming_pdf_values_warnings_and_export_gate(
    session, file, template, ref, supplier, currency, subtotal, tax, charge, adjustment, total, warning,
):
    record = session.upload("renamed.pdf", (ROOT / "incoming" / f"{file}.pdf").read_bytes())
    assert record["route"].blueprint_id == template
    session.extract(record["id"])
    result = record["result"]
    invoice = {"invoice_date": "2026-12-14"}
    if ref is not None:
        invoice["invoice_number"] = ref
    amounts = {key: {"amount": value, "currency": currency} for key, value in [
        ("subtotal", subtotal), ("tax", tax), (charge, adjustment), ("total", total),
    ]}
    assert result["extracted_data"] == {
        "invoice": invoice, "supplier": {"name": supplier}, "amounts": {"currency": currency, **amounts},
    }
    assert [(w["code"], w["field"], w["message"]) for w in result["warnings"]] == ([warning] if warning else [])
    assert record["state"] == ("needs review" if warning else "pending approval")
    assert record["approval"] is None
    assert result["metadata"]["blueprint_version"] == record["route"].blueprint["version"]
    lines = {item["line_number"]: item["text"] for item in record["document"]["pages"][0]["lines"]}
    for path, trace in result["field_trace"].items():
        if ref is None and path == "invoice.invoice_number":
            assert trace["value"] is None
            continue
        source = trace["source"]
        assert source["page"] == 1 and source["text"] == lines[source["line"]]
        assert source["text"].partition(":")[2].strip() == trace["raw_value"]
    if warning:
        with pytest.raises(ValueError):
            session.approve(record["id"], True)
    for kind in ("json", "csv", "zip"):
        with pytest.raises(ValueError, match="No approved documents"):
            session.export(kind)


def test_unknown_layout_cannot_borrow_a_known_filename_or_export(session):
    record = session.upload("press-valid.pdf", (ROOT / "incoming/unknown.pdf").read_bytes())
    assert record["state"] == "unknown"
    assert record["route"].blueprint_id is None and record["result"] is None
    with pytest.raises(ValueError, match="unique known template"):
        session.extract(record["id"])
    assert session.approved() == []
    with pytest.raises(ValueError, match="No approved documents"):
        session.export("json")
