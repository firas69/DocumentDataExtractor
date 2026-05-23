import json
from pathlib import Path

import pytest

from blueprint_authoring.ollama import Ollama, MODEL, ModelUnavailable
from normalizer import normalize_pdf_file

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("bad", [False, True])
def test_adapter_constrains_and_checks_response(monkeypatch, bad):
    client = Ollama()
    sample = normalize_pdf_file(ROOT / "evaluation/corpus/development/INV-700.pdf")
    config = json.loads((ROOT / "examples/embruns.json").read_text())
    def request(method, path, payload=None):
        if path == "/api/tags":
            return {"models": [{"name": MODEL, "digest": "test-only"}]}
        assert payload["format"]["additionalProperties"] is False
        assert payload["format"]["properties"]["anchors"]["items"]["enum"] == [1, 2]
        assert "INV-700.pdf" not in str(payload)
        proposal = config["proposal"] | ({"unexpected": 42} if bad else {})
        return dict(done=True, message={"content": json.dumps(proposal)})
    monkeypatch.setattr(client, "request", request)
    if bad:
        with pytest.raises(ModelUnavailable):
            client.generate([sample])
    else:
        assert client.generate([sample]).profile == "supplier-invoice-v1"
    assert client.events[0]["schema_valid"] is (not bad)
    assert client.events[0]["calls"] == 1


def test_offline_and_timeout(monkeypatch):
    client = Ollama()
    sample = normalize_pdf_file(ROOT / "evaluation/corpus/development/INV-700.pdf")
    def timeout(*args, **kwargs):
        raise TimeoutError("test timeout")
    monkeypatch.setattr("http.client.HTTPConnection.request", timeout)
    with pytest.raises(ModelUnavailable, match="test timeout"):
        client.generate([sample])
    assert client.events[0]["calls"] == 0
