from pathlib import Path

from classification import InvoiceClassifier
from classification.invoice_classifier import candidate_from_blueprint


def test_three_independent_signals_can_resolve_a_legacy_margin_match():
    blueprint = {
        "blueprint_id": "sample_print_run",
        "layout_identity": {"required_keywords": ["Printroom", "Dispatch"]},
        "fields": [{"required": True, "possible_labels": ["Edition", "Press"]}],
        "tables": [{"header_keywords": ["Copies"]}],
    }
    candidate = candidate_from_blueprint(blueprint, Path("sample.json"))
    other = candidate_from_blueprint({"blueprint_id": "unrelated"}, Path("other.json"))
    classifier = InvoiceClassifier([candidate, other])
    route = classifier.classify({"full_text": "Printroom\nEdition: Dawn\nCopies"}, "unlabeled.pdf")
    assert route.status == "known"
    assert route.blueprint_id == "sample_print_run"
    assert route.confidence == 0.60
    assert "clearly ahead" in route.reason
