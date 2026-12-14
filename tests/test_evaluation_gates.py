from pathlib import Path
import sys

import pytest

from blueprint_authoring.profile import Configuration
from evaluation import run

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def cases():
    return run.verify_manifest()


@pytest.fixture
def configs():
    return {
        lang: (Configuration.model_validate_json((ROOT / "examples" / f"{name}.json").read_bytes()), {})
        for lang, name in [("fr", "embruns"), ("en", "copper-fern")]
    }


@pytest.mark.parametrize("regression,expected_gate", [
    ("route", "valid_routing_exact"),
    ("abstention", "controls_abstain"),
    ("defect", "defects_detected"),
    ("evidence", "evidence_exact"),
])
def test_configured_catalog_rejects_case_regressions(monkeypatch, cases, configs, tmp_path,
                                                     regression, expected_gate):
    class RegressedSession(run.Session):
        def upload(self, name, data):
            record = super().upload(name, data)
            if (regression, name) in {("route", "INV-702.pdf"), ("abstention", "competing.pdf")}:
                record["state"] = "unknown"
            return record

        def extract(self, key):
            record = super().extract(key)
            if (regression, record["name"]) == ("defect", "INV-703.pdf"):
                record["result"]["warnings"][0]["code"] = "wrong_issue"
            if (regression, record["name"]) == ("evidence", "INV-702.pdf"):
                record["result"]["field_trace"]["amounts.total"]["source"]["line"] = 1
            return record

    monkeypatch.setattr(run, "Session", RegressedSession)
    result = run.evaluate("manual", configs, cases, tmp_path)
    with pytest.raises(ValueError, match=expected_gate):
        run.validate_gates({"manual": result})


@pytest.mark.parametrize("broken,expected", [
    (b"1200.00", "CSV financial value"),
    (b"EUR", "CSV source or currency"),
])
def test_evaluation_rejects_corrupt_csv(monkeypatch, configs, cases, tmp_path, broken, expected):
    export = run.Session.export

    def corrupted(session, kind):
        payload = export(session, kind)
        return payload.replace(broken, b"999") if kind == "csv" else payload

    monkeypatch.setattr(run.Session, "export", corrupted)
    with pytest.raises(ValueError, match=expected):
        run.evaluate("manual", configs, cases, tmp_path)


def test_evaluation_blocks_model_generation_before_inference(monkeypatch, tmp_path):
    original = run.Ollama.generate

    def evaluate(*args):
        run.Ollama().generate([])

    monkeypatch.setattr(run, "evaluate", evaluate)
    monkeypatch.setattr(sys, "argv", ["evaluation", "--out", str(tmp_path)])
    with pytest.raises(RuntimeError, match="Model generation attempted"):
        run.main()
    assert run.Ollama.generate is original
