from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

from blueprint_authoring.workflow import Session
from classification import load_blueprints
from normalizer import normalize_pdf_file

ROOT = Path(__file__).resolve().parents[1] / "examples/invoices"


@pytest.fixture
def session():
    return Session(load_blueprints([ROOT / "catalog"]))


def upload(session, sample, payload=None, name=None):
    data = payload if payload is not None else (ROOT / "incoming" / sample).read_bytes()
    record = session.upload(name or sample, data)
    return session.extract(record["id"])


def revised_pdf(name, original_ref, updated_ref):
    document = normalize_pdf_file(ROOT / "incoming" / name)
    output = BytesIO()
    pdf = Canvas(output)
    text = pdf.beginText(40, 760)
    for line in document["full_text"].splitlines():
        text.textLine(line.replace(original_ref, updated_ref))
    pdf.drawText(text)
    pdf.save()
    return output.getvalue()


def approve(session, record):
    session.approve(record["id"], confirmed=True)


@pytest.mark.parametrize("name", ["press-valid.pdf", "renamed.pdf"])
def test_identical_uploads_remain_separate_and_recover_after_removal(session, name):
    first = upload(session, "press-valid.pdf")
    duplicate = upload(session, "press-valid.pdf", name=name)
    assert duplicate["id"] != first["id"]
    assert "Identical PDF" in session.duplicate_issues(duplicate)[0]
    with pytest.raises(ValueError, match="Identical PDF"):
        approve(session, duplicate)
    approve(session, first)
    binding = first["approval"]["binding"]
    session.remove(duplicate["id"])
    assert session.approved()[0]["review"]["binding"] == binding
    duplicate = upload(session, "press-valid.pdf", name=name)
    session.remove(first["id"])
    assert not session.duplicate_issues(duplicate)
    approve(session, duplicate)
    assert [r["record_id"] for r in session.approved()] == [duplicate["id"]]


def test_different_pdf_bytes_with_same_business_identity_suspend_export(session):
    first = upload(session, "press-valid.pdf")
    approve(session, first)
    source = ROOT / "incoming/press-valid.pdf"
    writer = PdfWriter(clone_from=PdfReader(source))
    writer.add_metadata({"/Subject": "Alternate copy"})
    output = BytesIO()
    writer.write(output)
    duplicate = upload(session, source.name, output.getvalue(), "alternate.pdf")
    assert duplicate["digest"] != first["digest"]
    assert "Potential duplicate" in session.duplicate_issues(first)[0]
    with pytest.raises(ValueError, match="Potential duplicate"):
        approve(session, duplicate)
    for kind in ("json", "csv", "zip"):
        with pytest.raises(ValueError, match="No approved documents"):
            session.export(kind)
    session.remove(duplicate["id"])
    assert session.approved()[0]["record_id"] == first["id"]


def test_conflicting_amounts_and_identity_lifecycle(session):
    first = upload(session, "press-valid.pdf")
    data = revised_pdf("press-mismatch.pdf", "BOP-403", "bop-402")
    other = upload(session, "press-mismatch.pdf", data)
    assert "Conflicting amounts" in session.duplicate_issues(first)[0]
    assert "USD 141.50 vs USD 231.00" in session.duplicate_issues(first)[0]
    with pytest.raises(ValueError, match="Potential duplicate"):
        approve(session, first)
    session.classify(other)
    assert not session.duplicate_issues(first)
    approve(session, first)
    session.extract(other["id"])
    assert not session.approved()
    session.remove(other["id"])
    session.extract(first["id"])
    assert not session.approved()
    approve(session, first)


def test_same_reference_at_different_suppliers_can_be_exported(session):
    first = upload(session, "press-valid.pdf")
    data = revised_pdf("reliure-valid.pdf", "PBL-812", "BOP-402")
    other = upload(session, "reliure-valid.pdf", data)
    assert other["result"]["extracted_data"]["invoice"]["invoice_number"] == "BOP-402"
    approve(session, first)
    approve(session, other)
    assert len(session.approved()) == 2


@pytest.mark.parametrize("kind", ["json", "csv", "zip"])
def test_export_rejects_two_duplicate_approvals_even_with_valid_bindings(session, kind):
    first = upload(session, "press-valid.pdf")
    second = upload(session, "press-valid.pdf")
    approve(session, first)
    second.update(state="approved", approval={"binding": session._binding(second)})
    with pytest.raises(ValueError, match="Duplicate approvals"):
        session.export(kind)
