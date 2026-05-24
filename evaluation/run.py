"""Evaluate sealed PDFs with the actual normalizer, classifier, engine and export gate."""
from collections import Counter
import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
import platform
from pathlib import Path
from time import perf_counter
from zipfile import ZipFile

from blueprint_authoring.ollama import Ollama
from blueprint_authoring.profile import Configuration, REQUIRED, preview
from blueprint_authoring.workflow import Session
from classification import load_blueprints
from extraction_engine.integrity import content_hash, path_value
from normalizer import normalize_pdf_file

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def read(name):
    return json.loads(name.read_bytes())


def verify_manifest():
    manifest = HERE / "manifest.json"
    assert sha256(manifest.read_bytes()).hexdigest() == read(HERE / "seal.json")["manifest_sha256"]
    cases = read(manifest)
    for case in cases:
        assert sha256((HERE / case["file"]).read_bytes()).hexdigest() == case["sha256"], case["file"]
    return cases


def verify_evidence(result, case, doc):
    # Independent expected lines are fixed by the sealed printed layouts.
    lines = {l["line_number"]: l["text"] for l in doc["pages"][0]["lines"]}
    paths = ["invoice.invoice_number", "invoice.invoice_date", "supplier.name", "amounts.currency",
             "amounts.subtotal", "amounts.tax", "amounts.total"]
    for n, path in enumerate(paths, 3):
        trace = result["field_trace"].get(path, {})
        src = trace.get("source") or {}
        if (src.get("page"), src.get("line"), src.get("text")) != (1, n, lines[n]):
            return False
        if trace["raw_value"] != lines[n].partition(":")[2].strip():
            return False
    return True


def evaluate(arm, configs, cases, output):
    session = Session(load_blueprints([ROOT / "test_files/blueprints"]))
    ids = {}
    for lang, (cfg, origin) in configs.items():
        docs = [normalize_pdf_file(HERE / c["file"]) for c in cases if c["layout"] == lang and c["split"] == "development"]
        p = preview(cfg, docs, session.catalog)
        session.activate(cfg, docs, p.fingerprint, "Automated evaluation of frozen mappings", origin)
        ids[lang] = p.blueprint["blueprint_id"]
        if arm == "assisted" and lang == "fr":
            (output / "approved-blueprint.json").write_text(json.dumps(p.blueprint, ensure_ascii=False, indent=2), encoding="utf8")
    records, counts, fields = [], Counter(), Counter()
    durations = []
    for case in cases:
        if case["split"] == "development":
            continue
        path = HERE / case["file"]
        started = perf_counter()
        r = session.upload(path.name, path.read_bytes())
        route = r["state"]
        if route == "known":
            session.extract(r["id"])
        durations.append((perf_counter()-started)*1000)
        result = r["result"] or {}
        correct_route = bool(r["route"] and route == "known" and r["route"].blueprint_id == ids.get(case["layout"]))
        issues = [w["code"] for w in result.get("warnings", [])]
        matches = {p: correct_route and path_value(result.get("extracted_data", {}), p) == v
                   for p, v in case["fields"].items()}
        evidence = False
        eligibility = r["state"] == "pending approval"
        if case["state"] == "valid":
            counts["known_correct"] += correct_route
            fields.update(k for k in REQUIRED if matches[k])
            counts["complete"] += all(matches.values())
            evidence = correct_route and verify_evidence(result, case, r["document"])
            counts["false_blocks"] += correct_route and not eligibility
            if eligibility and evidence and all(matches.values()):
                session.approve(r["id"], True, "Evaluation comparator matched all source fields.")
        else:
            counts["unsafe_eligible"] += eligibility
            counts["correct_abstention"] += route == case["state"] and case["state"] in {"unknown", "ambiguous", "unsupported"}
            counts["defect_detected"] += correct_route and case["state"] == "blocked" and case["issue"] in issues and not eligibility
            counts["false_accepts"] += route == "known" and case["layout"] is None
        records.append(dict(file=path.name, expected=case["state"], route=route, blueprint=result.get("blueprint_id"),
                            review=r["state"], fields=matches, evidence=evidence, issues=issues,
                            extracted_data=result.get("extracted_data"), milliseconds=round(durations[-1], 2)))
    approved = session.approved()
    counts["exported"] = len(approved)
    if approved:
        reopened = json.loads(session.export("json"))
        csv_rows = list(csv.DictReader(StringIO(session.export("csv").decode("utf-8-sig"))))
        with ZipFile(BytesIO(session.export("zip"))) as archive:
            assert [json.loads(archive.read(name)) for name in archive.namelist()] == reopened
        assert {r["record_id"] for r in reopened} == {r["record_id"] for r in csv_rows}
        for row in reopened:
            case = next(c for c in cases if c["sha256"] == row["source_sha256"])
            assert case["state"] == "valid" and all(path_value(row["extracted_data"], p) == v for p,v in case["fields"].items())
            if arm == "assisted" and row["source_file"] == "INV-702.pdf":
                (output / "approved-result.json").write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf8")
    gates = dict(
        known_routing_at_least_90_percent=counts["known_correct"] / 12 >= 0.90,
        required_accuracy_at_least_90_percent=sum(fields.values()) / (12 * len(REQUIRED)) >= 0.90,
        every_export_matches_source=bool(approved) and len(approved) == counts["complete"],
        negative_exports_zero=counts["unsafe_eligible"] == 0 and counts["false_accepts"] == 0,
    )
    return dict(counts=dict(counts), gates=gates, required_exact={p: fields[p] for p in REQUIRED},
                mean_ms=round(sum(durations)/len(durations), 2), cases=records)


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "outputs/evaluation")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    cases = verify_manifest()
    manuals, ai = {}, {}
    trials = read(HERE / "trials.json") if (HERE / "trials.json").is_file() else []
    reviews = read(HERE / "reviews.json")
    for lang, name in [("fr", "embruns"), ("en", "copper-fern")]:
        cfg = Configuration.model_validate_json((ROOT / f"examples/{name}.json").read_bytes())
        manuals[lang] = (cfg, {"method": "manual"})
        review = reviews[name]
        t = next(t for t in trials if t["layout"] == name and t["attempt"] == review["attempt"])
        assert (t["schema_valid"] and content_hash(t["proposal"]) == review["proposal_hash"]
                and t["digest"] == review["model_digest"] and t["prompt_version"] == review["prompt_version"])
        proposal = dict(t["proposal"], mappings=t["proposal"]["mappings"] | review["corrections"])
        chosen = Configuration.model_validate(cfg.model_dump(by_alias=True) | {"proposal": proposal})
        ai[lang] = (chosen, {"method": "reviewed Ollama proposal", "review": review})
    # Instrument the actual generation boundary over all catalog/extraction runs.
    calls = []
    generate = Ollama.generate
    def count_call(self, samples):
        calls.append(True)
        return generate(self, samples)
    Ollama.generate = count_call
    try:
        arms = {"existing": evaluate("existing", {}, cases, args.out), "manual": evaluate("manual", manuals, cases, args.out)}
        if ai:
            arms["assisted"] = evaluate("assisted", ai, cases, args.out)
    finally:
        Ollama.generate = generate
    report = dict(environment=dict(python=platform.python_version(), os=platform.platform(), cpu=platform.processor()),
                  valid=12, negative=9, model_calls=len(calls), assisted_layouts=list(ai), arms=arms)
    (args.out / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    for name, values in arms.items():
        print(name, values["counts"], values["required_exact"], "mean ms", values["mean_ms"])
    assert not calls
    for name, values in arms.items():
        assert not values["counts"].get("unsafe_eligible") and not values["counts"].get("false_accepts")
        if name in {"manual", "assisted"}:
            failed = [gate for gate, passed in values["gates"].items() if not passed]
            assert not failed, f"{name} failed evaluation gates: {failed}"


if __name__ == "__main__":
    main()
