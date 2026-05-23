"""Benchmark real generation on development samples only. Run as a module."""
import argparse
import json
from pathlib import Path

from blueprint_authoring.ollama import Ollama, MODEL
from blueprint_authoring.profile import Configuration, preview
from classification import load_blueprints
from normalizer import normalize_pdf_file

ROOT = Path(__file__).resolve().parents[1]
CASES = [("embruns", "INV"), ("copper-fern", "CF")]


def trial(model, port, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    client = Ollama(model=model, port=port)
    report = []
    catalog = load_blueprints([ROOT / "test_files/blueprints"])
    for name, prefix in CASES:
        manual = Configuration.model_validate_json((ROOT / f"examples/{name}.json").read_bytes())
        samples = [normalize_pdf_file(ROOT / f"evaluation/corpus/development/{prefix}-{i}.pdf") for i in (701, 700)]
        for run in range(1, 4):
            details = dict(layout=name, attempt=run)
            try:
                draft = client.generate(samples)
                config = manual.model_copy(update={"proposal": draft})
                expected = manual.proposal.mappings.model_dump(by_alias=True)
                details.update(proposal=draft.model_dump(by_alias=True),
                               correct_mappings=sum(value == expected[key] for key, value
                                                    in draft.mappings.model_dump(by_alias=True).items()))
                checked = preview(config, samples, catalog)
                details["issues"] = checked.issues
            except ValueError as exc:
                details["error"] = str(exc)
            details.update(client.events[-1])
            report.append(details)
            output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
            print(name, run, details.get("seconds"), details.get("issues", details.get("error")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--port", type=int, default=11434)
    parser.add_argument("--out", type=Path, default=ROOT / "outputs/trials.json")
    args = parser.parse_args()
    trial(args.model, args.port, args.out)
