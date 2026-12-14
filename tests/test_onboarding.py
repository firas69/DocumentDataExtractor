from copy import deepcopy
from decimal import Decimal
from io import BytesIO
import csv
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from pydantic import ValidationError
from classification import load_blueprints
from extraction_engine import ExtractionEngine
from normalizer import normalize_pdf_file
from blueprint_authoring.profile import Configuration, compile_config, preview
from blueprint_authoring.workflow import Session, csv_cell

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "evaluation/corpus"
CONFIG = Configuration.model_validate_json((ROOT / "examples/embruns.json").read_bytes())


@pytest.fixture
def samples():
    return [normalize_pdf_file(CORPUS / "development" / f"INV-{i}.pdf") for i in [701, 700]]


@pytest.fixture
def session(samples):
    state = Session(load_blueprints([ROOT / "examples/invoices/catalog"]))
    checked = preview(CONFIG, samples, state.catalog)
    assert not checked.issues
    state.activate(CONFIG, samples, checked.fingerprint, "Verified printed amounts", {"method": "manual test"})
    return state


def test_approval_binding_and_exports(session, samples):
    data = (CORPUS / "development/INV-701.pdf").read_bytes()
    first, other = (session.upload("duplicate.pdf", data) for _ in range(2))
    assert first["id"] != other["id"] and first["digest"] == other["digest"]
    for r in [first, other]:
        session.extract(r["id"])
    with pytest.raises(ValueError):
        session.export("json")
    session.approve(first["id"], True)
    row, = json.loads(session.export("json"))
    assert row["field_trace"]["amounts.total"]["source"] == dict(page=1, line=9, label_line=9,
                                                                  label_text="Net à payer: 960,00", text="Net à payer: 960,00")
    assert row["extracted_data"]["amounts"]["total"] == dict(amount="960.00", currency="EUR")
    assert next(csv.DictReader(session.export("csv").decode("utf-8-sig").splitlines()))["amounts.total"] == "960.00"
    assert ZipFile(BytesIO(session.export("zip"))).namelist() == [first["id"] + ".json"]
    first["result"]["extracted_data"]["amounts"]["total"]["amount"] = "963.00"
    with pytest.raises(ValueError, match="Stale"):
        session.export("json")
    session.extract(first["id"])
    assert not session.approved()
    assert csv_cell(" =sum(1)") == "' =sum(1)" and csv_cell(Decimal("-5")) == Decimal("-5")


def test_sample_and_configuration_changes_invalidate_preview(session, samples):
    checked = preview(CONFIG, samples)
    for config, docs in [(CONFIG.model_copy(update={"name": "New"}), samples), (CONFIG, samples[:1])]:
        with pytest.raises(ValueError):
            session.activate(config, docs, checked.fingerprint, "OK", {})


def test_invalid_configuration(samples):
    data = CONFIG.model_dump(by_alias=True)
    data["proposal"]["regex"] = ".*"
    with pytest.raises(ValidationError):
        Configuration.model_validate(data)
    for key, value in [("amounts.total", 7), ("amounts.total", 99), ("amounts.tax", 4)]:
        data = CONFIG.model_dump(by_alias=True)
        data["proposal"]["mappings"][key] = value
        with pytest.raises(ValueError):
            compile_config(Configuration.model_validate(data), samples)
    with pytest.raises(ValueError):
        compile_config(CONFIG.model_copy(update={"name": "../outside"}), samples)


def test_literal_immediate_same_page_and_duplicate(samples):
    blueprint = compile_config(CONFIG, samples)
    field = blueprint["fields"][0]
    field["extraction"]["position"] = "next"
    doc = deepcopy(samples[0])
    lines = doc["pages"][0]["lines"]
    lines[2]["text"] = "Réf. facture"
    lines[3]["text"] = "X-91"
    run = lambda: ExtractionEngine().extract(doc, blueprint)["field_trace"]["invoice.invoice_number"]
    assert run()["raw_value"] == "X-91"
    doc["pages"].append({"page_number": 2, "lines": [lines.pop(3)]})
    assert run()["value"] is None
    lines.append(dict(lines[2]))
    assert run()["status"] == "invalid"


def test_nested_balance_and_routing_on_development(session, samples):
    bp = next(iter(session.active.values()))["blueprint"]
    doc = deepcopy(samples[0])
    doc["pages"][0]["lines"][-1]["text"] = "Net à payer: 965,00"
    result = ExtractionEngine().extract(doc, bp)
    assert [w["code"] for w in result["warnings"]] == ["numeric_inconsistency"]
    r = session.upload("control.pdf", (CORPUS / "development/one-anchor.pdf").read_bytes())
    assert r["state"] == "unknown"
    assert session.upload("bad.pdf", b"bad")["state"] == "unsupported"
