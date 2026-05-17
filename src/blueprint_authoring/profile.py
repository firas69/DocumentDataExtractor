"""Invoice policy and deterministic compiler, outside the extraction engine."""
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal
import re
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, create_model

from classification.invoice_classifier import InvoiceClassifier, candidate_from_blueprint
from extraction_engine import ExtractionEngine
from extraction_engine.integrity import content_hash

PROFILE = "supplier-invoice-v1"
FIELDS = {"invoice.invoice_number": "string", "invoice.invoice_date": "date", "supplier.name": "string",
          "amounts.total": "money", "amounts.currency": "currency_code", "amounts.subtotal": "money",
          "amounts.tax": "money", "amounts.discount": "money", "amounts.shipping": "money"}
REQUIRED = tuple(FIELDS)[:5]
Line = Annotated[int, Field(ge=1, le=120)]
OptionalLine = Annotated[int, Field(ge=0, le=120)]


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


# Aliases are the public canonical paths, internal attribute names are valid Python.
Mappings = create_model("Mappings", __base__=Closed, **{
    key.replace(".", "_"): (Line if key in REQUIRED else OptionalLine, Field(alias=key))
    for key in FIELDS
})


class Proposal(Closed):
    profile: Literal["supplier-invoice-v1"]
    anchors: Annotated[list[Line], Field(min_length=2, max_length=4)]
    mappings: Mappings


class Configuration(Closed):
    name: Annotated[str, Field(min_length=1, max_length=64)]
    currency: Literal["EUR", "USD"]
    decimal: Literal[",", "."]
    proposal: Proposal


def sample_lines(document):
    if len(document.get("pages", [])) != 1:
        raise ValueError("Onboarding requires a single text page.")
    lines = document["pages"][0]["lines"]
    if len(lines) > 120 or len(document["full_text"]) > 6000 or any(l["line_number"] > 120 for l in lines):
        raise ValueError("Sample exceeds 120 lines or 6,000 characters.")
    return {line["line_number"]: line["text"].strip() for line in lines}


def heading_candidates(samples: list[dict], sources: list[dict[int, str]]) -> dict[int, str]:
    """Enumerate recurring standalone text. The compiler also excludes mapped labels and values."""
    return {number: text for number, text in sources[0].items()
            if 1 <= len(text) <= 80 and text.isprintable() and ":" not in text
            and not any(c.isdigit() for c in text)
            and all(text in source.values() for source in sources[1:])
            and not any(text.casefold() in Path(doc["source_file"]).stem.casefold() for doc in samples)}


def identifier(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub("[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    if not slug or any(c in name for c in "/\\:") or ".." in name or not name.isprintable():
        raise ValueError("Choose a printable template name without path characters.")
    return "supplier-" + slug


def compile_config(config: Configuration, samples: list[dict]) -> dict:
    if not 1 <= len(samples) <= 2:
        raise ValueError("Select one or two representative invoices.")
    sources = [sample_lines(doc) for doc in samples]
    first = sources[0]
    def literal(number):
        text = first.get(number, "")
        if not text or len(text) > 200 or not text.isprintable():
            raise ValueError(f"Invalid evidence at page 1 line {number}.")
        return text

    anchors = [literal(n) for n in config.proposal.anchors]
    if len(set(a.casefold() for a in anchors)) != len(anchors):
        raise ValueError("Choose distinct static anchor lines.")
    mappings = config.proposal.mappings.model_dump(by_alias=True)
    fields, labels, values = [], set(), set()
    for path, number in mappings.items():
        if number == 0:
            continue
        text = literal(number)
        label, delimiter, value = text.partition(":")
        label = label.strip()
        if not re.fullmatch(r"[^:\d\n]{1,64}", label) or label.casefold() in labels:
            raise ValueError(f"Invalid or duplicate printed label for {path}.")
        labels.add(label.casefold())
        position = "inline" if delimiter and value.strip() else "next"
        values.add((value.strip() if position == "inline" else first.get(number + 1, "")).casefold())
        fields.append(dict(name=path, output_key=path, required=path in REQUIRED, data_type=FIELDS[path],
                           possible_labels=[label], extraction_strategy="literal_label", extraction={"position": position},
                           normalization=dict(currency=config.currency, decimal=config.decimal)))
    eligible = set(heading_candidates(samples, sources).values())
    for anchor in anchors:
        if anchor not in eligible or anchor.casefold() in labels | values:
            raise ValueError(f"Anchor must be a recurring static heading: {anchor!r}.")
    for f in fields:
        f["extraction"]["reserved"] = sorted(labels | {a.casefold() for a in anchors})
    additions = ["amounts.subtotal"] + [p for p in ("amounts.tax", "amounts.shipping") if mappings[p]]
    bp = dict(blueprint_id=identifier(config.name), document_family="supplier_invoice", profile=PROFILE,
              blueprint_metadata={"blueprint_name": config.name}, routing_anchors=anchors, fields=fields,
              balance_check=dict(currency="amounts.currency", total="amounts.total", add=additions,
                                 subtract=["amounts.discount"] if mappings["amounts.discount"] else []))
    return dict(bp, version=content_hash(bp)[:12])


@dataclass
class Preview:
    config: Configuration
    blueprint: dict
    results: list[dict]
    issues: list[str]
    sample_hashes: list[str]
    fingerprint: str


def preview(config, samples, catalog=()):
    blueprint = compile_config(config, samples)
    candidate = candidate_from_blueprint(blueprint, Path("session"))
    others = [c for c in catalog if c.blueprint_id != candidate.blueprint_id]
    classifier = InvoiceClassifier([*others, candidate])
    results, issues = [], []
    for doc in samples:
        route = classifier.classify(doc, doc["source_file"])
        if route.blueprint_id != candidate.blueprint_id:
            issues.append("Sample does not route uniquely to this template.")
        result = ExtractionEngine().extract(doc, blueprint)
        results.append(result)
        issues.extend(w["message"] for w in result["warnings"])
        for path, trace in result["field_trace"].items():
            if trace["value"] is None:
                issues.append(f"Mapping {path} lacks a verified value on a sample.")
    hashes = [doc["metadata"]["sha256"] for doc in samples]
    fingerprint = content_hash([config.model_dump(by_alias=True), hashes, blueprint])
    return Preview(config, blueprint, results, issues, hashes, fingerprint)
