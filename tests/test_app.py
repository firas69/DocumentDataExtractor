from copy import deepcopy
from pathlib import Path
from streamlit.testing.v1 import AppTest

from blueprint_authoring.profile import Configuration, preview
from normalizer import normalize_pdf_file

ROOT = Path(__file__).resolve().parents[1]


def test_workspace_views_and_reset():
    app = AppTest.from_file(str(ROOT / "src/gui/streamlit_app.py")).run()
    assert not app.exception
    assert app.header[0].value == "Extract documents"
    workspace = app.session_state["workspace"]
    assert {c.blueprint_id for c in workspace.catalog} == {
        "supplier-brindle-orbit-press", "supplier-papier-brumelune",
    }
    assert workspace.records == {}
    app.radio[0].set_value("Author blueprint").run()
    assert not app.exception and app.header[0].value == "Author an invoice blueprint"
    app.sidebar.button[0].click().run()
    assert not app.exception


def files(*paths):
    return [(path.name, path.read_bytes(), "application/pdf") for path in paths]


def click(app, label):
    next(button for button in app.button if button.label == label).click().run()
    assert not app.exception and not app.error


def test_review_survives_workspace_navigation_and_subsequent_upload():
    app = AppTest.from_file(str(ROOT / "src/gui/streamlit_app.py"), default_timeout=15).run()
    workspace = app.session_state["workspace"]
    corpus = ROOT / "evaluation/corpus"
    samples = [normalize_pdf_file(corpus / f"development/INV-{number}.pdf") for number in (701, 700)]
    config = Configuration.model_validate_json((ROOT / "examples/embruns.json").read_bytes())
    checked = preview(config, samples, workspace.catalog)
    workspace.activate(config, samples, checked.fingerprint, "Fixture mapping", {})

    app.file_uploader[0].set_value(files(corpus / "valid/INV-702.pdf", corpus / "edge/INV-703.pdf")).run()
    click(app, "Classify uploads")
    ids = list(workspace.records)
    for record_id in ids:
        app.button(key=record_id + "extract").click().run()
    app.checkbox[0].check().run()
    click(app, "Approve result")
    approved = workspace.export("json")
    original_records = deepcopy(workspace.records)
    assert [r["state"] for r in original_records.values()] == ["approved", "needs review"]

    app.radio[0].set_value("Author blueprint").run()
    app.radio[0].set_value("Extract documents").run()
    assert not app.file_uploader[0].value
    app.file_uploader[0].set_value(files(ROOT / "examples/invoices/incoming/press-valid.pdf")).run()
    assert all(workspace.records.get(key) == record for key, record in original_records.items())
    click(app, "Classify uploads")
    click(app, "Classify uploads")
    assert len(workspace.records) == 3
    assert all(workspace.records[key] == record for key, record in original_records.items())
    assert workspace.export("json") == approved
    added_id, = workspace.records.keys() - original_records.keys()
    app.button(key=added_id + "remove").click().run()
    assert list(workspace.records) == ids and workspace.export("json") == approved

    app.button(key=ids[0] + "extract").click().run()
    assert workspace.records[ids[0]]["state"] == "pending approval"
    assert workspace.approved() == []


def test_remove_record_without_reimporting_the_same_upload():
    app = AppTest.from_file(str(ROOT / "src/gui/streamlit_app.py"), default_timeout=15).run()
    workspace = app.session_state["workspace"]
    good = ROOT / "examples/invoices/incoming/press-valid.pdf"
    bad = ROOT / "examples/invoices/incoming/unknown.pdf"
    app.file_uploader[0].set_value(files(good, bad)).run()
    click(app, "Classify uploads")
    good_id, bad_id = workspace.records
    click(app, "Extract")
    app.checkbox[0].check().run()
    click(app, "Approve result")
    app.button(key=good_id + "remove").click().run()
    assert not app.exception and list(workspace.records) == [bad_id]
    assert workspace.approved() == []
    assert {f.name for f in app.file_uploader[0].value} == {good.name, bad.name}
    click(app, "Classify uploads")
    assert list(workspace.records) == [bad_id]

    app.file_uploader[0].clear().run()
    assert list(workspace.records) == [bad_id]
    app.file_uploader[0].set_value(files(good)).run()
    click(app, "Classify uploads")
    assert len(workspace.records) == 2 and good_id not in workspace.records
    click(app, "Clear session")
    assert app.session_state["workspace"].records == {}
