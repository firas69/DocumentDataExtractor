from copy import deepcopy
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader, PdfWriter
import pytest
from blueprint_authoring.profile import Configuration, compile_config, preview
from blueprint_authoring.workflow import Session
from classification import InvoiceClassifier
from classification.invoice_classifier import candidate_from_blueprint
from extraction_engine import ExtractionEngine
from normalizer import normalize_pdf_file, normalize_pdf_bytes, PdfNormalizationError

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "evaluation/corpus/development/INV-701.pdf"


@pytest.fixture
def example():
    return Configuration.model_validate_json((ROOT / "examples/embruns.json").read_bytes()), [normalize_pdf_file(SAMPLE)]


@pytest.mark.parametrize("text,code", [
    ("Net à payer: NaN", "invalid_value"), ("Net à payer: USD 960,00", "invalid_value"),
    ("Net à payer:", "required_missing"), ("Net à payer: 960,02", "numeric_inconsistency"),
    ("Net à payer: 960,01", None), ("Net à payer: 960,00", None)])
def test_currency_and_one_cent_tolerance(example, text, code):
    config, docs = example
    bp = compile_config(config, docs)
    docs[0]["pages"][0]["lines"][-1]["text"] = text
    result = ExtractionEngine().extract(docs[0], bp)
    codes = {w["code"] for w in result["warnings"]}
    if code:
        assert code in codes
    else:
        assert not codes


def test_unavailable_operand_and_ambiguous_date(example):
    config, docs = example
    bp = compile_config(config, docs)
    lines = docs[0]["pages"][0]["lines"]
    lines[3]["text"] = "Date d'émission: 02/03/2026"
    del lines[7]
    result = ExtractionEngine().extract(docs[0], bp)
    assert result["metadata"]["balance_check"] == "not evaluated"
    assert {"balance_unverified", "invalid_value"} <= {w["code"] for w in result["warnings"]}


def test_competing_templates_and_new_catalog_invalidate_review(example):
    config, docs = example
    draft = preview(config, docs)
    session = Session()
    session.activate(config, docs, draft.fingerprint, "Sample reviewed", {})
    record = session.upload(SAMPLE.name, SAMPLE.read_bytes())
    session.extract(record["id"])
    session.approve(record["id"], True)
    other = config.model_copy(update={"name": "Another vendor"})
    assert preview(other, docs, session.catalog).issues
    second = candidate_from_blueprint(compile_config(other, docs), Path("session"))
    route = InvoiceClassifier([*session.catalog, second]).classify(docs[0], SAMPLE.name)
    assert route.status == "ambiguous" and route.blueprint is None
    assert all(c["score"] == 1 and not c["missing"] for c in route.candidates)
    # Wider catalog changes the binding even when that new layout does not match this invoice.
    en = Configuration.model_validate_json((ROOT / "examples/copper-fern.json").read_bytes())
    edocs = [normalize_pdf_file(SAMPLE.with_name("CF-701.pdf"))]
    second_preview = preview(en, edocs, session.catalog)
    session.activate(en, edocs, second_preview.fingerprint, "Reviewed English sample", {})
    assert record["state"] == "known" and record["result"] is None and not session.approved()


@pytest.mark.parametrize("mode", ["encrypted", "partial", "oversize", "empty"])
def test_unsupported_pdf_isolation(mode):
    writer = PdfWriter()
    writer.add_page(PdfReader(SAMPLE).pages[0])
    if mode == "encrypted":
        writer.encrypt("example")
    elif mode == "partial":
        writer.add_blank_page(width=200, height=200)
    payload = BytesIO()
    writer.write(payload)
    data = {"oversize": b"x" * (5*1024*1024+1), "empty": b""}.get(mode, payload.getvalue())
    with pytest.raises(PdfNormalizationError):
        normalize_pdf_bytes(data, "check.pdf")
