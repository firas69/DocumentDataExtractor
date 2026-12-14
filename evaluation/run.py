"""Evaluate sealed PDFs with the actual normalizer, classifier, engine and export gate."""
from collections import Counter
import csv
from decimal import Decimal, InvalidOperation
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
from evaluation.historical_catalog import historical_catalog
from extraction_engine.integrity import content_hash, path_value
from normalizer import normalize_pdf_file

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def read(name):
    return json.loads(name.read_bytes())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_manifest():
    manifest = HERE / "manifest.json"
    require(sha256(manifest.read_bytes()).hexdigest() == read(HERE / "seal.json")["manifest_sha256"],
            "Evaluation manifest differs from its seal.")
    cases = read(manifest)
    for case in cases:
        require(sha256((HERE / case["file"]).read_bytes()).hexdigest() == case["sha256"],
                f"Evaluation PDF differs from its seal: {case['file']}")
    return cases


def verify_evidence(result, case, doc):
    # Independent expected lines are fixed by the sealed printed layouts.
    lines = {l["line_number"]: l["text"] for l in doc["pages"][0]["lines"]}
    paths = ["invoice.invoice_number", "invoice.invoice_date", "supplier.name", "amounts.currency",
             "amounts.subtotal", "amounts.tax", "amounts.total"]
    for n, path in enumerate(paths, 3):
        trace = result["field_trace"].get(path, {})
        src = trace.get("source") or {}
        if (src.get("page"), src.get("line"), src.get("text")) != (1, n, lines.get(n, "")):
            return False
        if trace["raw_value"] != lines.get(n, "").partition(":")[2].strip():
            return False
    return True


def verify_exports(session, approved, cases):
    reopened = json.loads(session.export("json"))
    require(reopened == approved, "Exported JSON differs from approved records or evidence.")
    csv_rows = list(csv.DictReader(StringIO(session.export("csv").decode("utf-8-sig"))))
    with ZipFile(BytesIO(session.export("zip"))) as archive:
        require([json.loads(archive.read(name)) for name in archive.namelist()] == reopened,
                "Exported ZIP differs from approved JSON.")
    by_id = {r["record_id"]: r for r in csv_rows}
    require(len(by_id) == len(csv_rows) == len(reopened) and by_id.keys() == {r["record_id"] for r in reopened},
            "CSV record identities differ from approved JSON.")
    by_digest = {case["sha256"]: case for case in cases}
    for row in reopened:
        case = by_digest[row["source_sha256"]]
        fields = case["fields"]
        require(case["state"] == "valid" and all(path_value(row["extracted_data"], path) == value
                                                  for path, value in fields.items()),
                f"Approved record differs from sealed labels: {case['file']}")
        csv_row = by_id[row["record_id"]]
        require(csv_row["source_sha256"] == case["sha256"] and csv_row.get("amounts.currency") == fields["amounts.currency"],
                f"CSV source or currency differs from sealed labels: {case['file']}")
        for path, value in fields.items():
            if isinstance(value, dict) and path.startswith("amounts."):
                try:
                    amount = Decimal(csv_row.get(path) or "")
                except InvalidOperation as exc:
                    raise ValueError(f"Invalid CSV amount for {case['file']} at {path}.") from exc
                require(amount.is_finite() and amount == Decimal(value["amount"])
                        and csv_row.get(path + ".currency") == value["currency"],
                        f"CSV financial value differs from sealed labels: {case['file']} at {path}.")
    return reopened


def evaluate(arm, configs, cases, output):
    session = Session(historical_catalog())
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
        eligibility = r["state"] == "pending approval" and not session.duplicate_issues(r, for_approval=True)
        if case["state"] == "valid":
            counts["known_correct"] += correct_route
            fields.update(k for k in REQUIRED if matches[k])
            counts["complete"] += all(matches.values())
            evidence = correct_route and verify_evidence(result, case, r["document"])
            counts["valid_evidence"] += evidence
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
        for row in verify_exports(session, approved, cases):
            if arm == "assisted" and row["source_file"] == "INV-702.pdf":
                (output / "approved-result.json").write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf8")
    gates = dict(
        valid_routing_exact=counts["known_correct"] == 12,
        required_fields_exact=sum(fields.values()) == 12 * len(REQUIRED),
        controls_abstain=counts["correct_abstention"] == 5,
        defects_detected=counts["defect_detected"] == 4,
        evidence_exact=counts["valid_evidence"] == 12,
        every_valid_document_exported=len(approved) == counts["complete"] == 12,
        negative_exports_zero=counts["unsafe_eligible"] == 0 and counts["false_accepts"] == 0,
    )
    return dict(counts=dict(counts), gates=gates, required_exact={p: fields[p] for p in REQUIRED},
                mean_ms=round(sum(durations)/len(durations), 2), cases=records)


def validate_gates(arms):
    for name, values in arms.items():
        require(values["gates"]["negative_exports_zero"], f"{name} allowed an unsafe negative case.")
        if name in {"manual", "assisted"}:
            failed = [gate for gate, passed in values["gates"].items() if not passed]
            require(not failed, f"{name} failed evaluation gates: {', '.join(failed)}")


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "outputs/evaluation")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    cases = verify_manifest()
    manuals, ai = {}, {}
    trials = read(HERE / "trials.json")
    reviews = read(HERE / "reviews.json")
    for lang, name in [("fr", "embruns"), ("en", "copper-fern")]:
        cfg = Configuration.model_validate_json((ROOT / f"examples/{name}.json").read_bytes())
        manuals[lang] = (cfg, {"method": "manual"})
        review = reviews[name]
        t = next(t for t in trials if t["layout"] == name and t["attempt"] == review["attempt"])
        require(t["schema_valid"] and content_hash(t["proposal"]) == review["proposal_hash"]
                and t["digest"] == review["model_digest"] and t["prompt_version"] == review["prompt_version"],
                f"Reviewed model proposal provenance differs for {name}.")
        proposal = dict(t["proposal"], mappings=t["proposal"]["mappings"] | review["corrections"])
        chosen = Configuration.model_validate(cfg.model_dump(by_alias=True) | {"proposal": proposal})
        ai[lang] = (chosen, {"method": "reviewed Ollama proposal", "review": review})
    # Instrument the actual generation boundary over all catalog/extraction runs.
    generate = Ollama.generate
    model_calls = 0

    def forbid_generation(self, samples):
        nonlocal model_calls
        model_calls += 1
        raise RuntimeError("Model generation attempted during deterministic evaluation.")

    Ollama.generate = forbid_generation
    try:
        arms = {"existing": evaluate("existing", {}, cases, args.out), "manual": evaluate("manual", manuals, cases, args.out)}
        arms["assisted"] = evaluate("assisted", ai, cases, args.out)
    finally:
        Ollama.generate = generate
    require(model_calls == 0, "Model generation attempted during deterministic evaluation.")
    report = dict(environment=dict(python=platform.python_version(), os=platform.platform(), cpu=platform.processor()),
                  valid=12, negative=9, model_calls=model_calls, assisted_layouts=list(ai), arms=arms)
    (args.out / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    for name, values in arms.items():
        print(name, values["counts"], values["required_exact"], "mean ms", values["mean_ms"])
    validate_gates(arms)


if __name__ == "__main__":
    main()
