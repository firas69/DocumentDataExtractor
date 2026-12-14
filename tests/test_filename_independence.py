from pathlib import Path

from blueprint_authoring.profile import Configuration, heading_candidates, preview, sample_lines
from normalizer import normalize_pdf_bytes

ROOT = Path(__file__).resolve().parents[1]


def test_renaming_sample_pdfs_preserves_headings_blueprint_and_extraction():
    cfg = Configuration.model_validate_json((ROOT / "examples/embruns.json").read_bytes())
    corpus = ROOT / "evaluation/corpus/development"
    originals = [normalize_pdf_bytes((corpus / name).read_bytes(), name) for name in ("INV-701.pdf", "INV-700.pdf")]
    renamed = [normalize_pdf_bytes((corpus / name).read_bytes(), "Atelier des Embruns - " + name)
               for name in ("INV-701.pdf", "INV-700.pdf")]
    assert heading_candidates(list(map(sample_lines, originals))) == heading_candidates(list(map(sample_lines, renamed)))
    before, after = preview(cfg, originals), preview(cfg, renamed)
    assert not before.issues and not after.issues
    assert before.blueprint == after.blueprint and before.fingerprint == after.fingerprint
    for old, new in zip(before.results, after.results, strict=True):
        assert old["document_id"] != new["document_id"]
        assert {key: value for key, value in old.items() if key != "document_id"} == {
            key: value for key, value in new.items() if key != "document_id"
        }
