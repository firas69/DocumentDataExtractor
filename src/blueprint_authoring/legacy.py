"""Validate user-supplied legacy dictionaries before diagnostic-only activation."""
import json
import re
from pathlib import Path

from classification.invoice_classifier import InvoiceClassifier, candidate_from_blueprint
from extraction_engine import ExtractionEngine
from extraction_engine.integrity import content_hash
from extraction_engine.models import Blueprint

SIMPLE = {"label_neighbor", "label_value", "fallback_search", "currency_detection", "symbol_or_code_detection"}
TYPES = {"string", "date", "number", "money", "currency", "weight", "currency_code"}


def words(values):
    if not isinstance(values, list) or len(values) > 32 or not all(
        isinstance(s, str) and 0 < len(s) <= 80 and s.isprintable() for s in values
    ):
        raise ValueError("Expected a bounded list of printable labels.")


def keys(obj, allowed):
    if not isinstance(obj, dict) or set(obj) - set(allowed):
        raise ValueError("Unrecognized configuration key in imported legacy blueprint.")


def key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,79}", value) or ".." in value:
        raise ValueError("Unsafe legacy identifier.")


def validate_legacy(raw: bytes, catalog):
    if len(raw) > 32768:
        raise ValueError("Configuration exceeds 32 KiB.")
    data = json.loads(raw)
    for candidate in catalog:
        if content_hash(candidate.blueprint) == content_hash(data):
            return candidate.blueprint
    keys(data, ["blueprint_id", "version", "document_family", "fields", "tables", "layout_identity"])
    key(data.get("blueprint_id"))
    key(data.get("document_family", "document"))
    if "version" in data and not isinstance(data["version"], str):
        raise ValueError("Expected a version string.")
    fields, tables = data.get("fields"), data.get("tables", [])
    if not isinstance(fields, list) or not 1 <= len(fields) <= 40 or not isinstance(tables, list) or len(tables) > 4:
        raise ValueError("Expected 1–40 fields and at most four simple tables.")
    layout = data.get("layout_identity", {})
    keys(layout, ["required_keywords", "optional_keywords"])
    for labels in layout.values():
        words(labels)
    for field in fields:
        keys(field, ["name", "output_key", "data_type", "required", "possible_labels", "extraction_strategy"])
        key(field.get("name"))
        key(field.get("output_key", field["name"]))
        words(field.get("possible_labels", []))
        if field.get("extraction_strategy", "fallback_search") not in SIMPLE or field.get("data_type", "string") not in TYPES:
            raise ValueError("Unsupported legacy field strategy or type.")
    for table in tables:
        keys(table, ["table_name", "output_key", "required", "detection_strategy", "header_keywords", "start_markers", "end_markers", "columns"])
        key(table.get("table_name"))
        key(table.get("output_key", table["table_name"]))
        if table.get("detection_strategy", "header_based") not in {"header_based", "marker_based"}:
            raise ValueError("Unsupported legacy table strategy.")
        for k in ("header_keywords", "start_markers", "end_markers"):
            words(table.get(k, []))
        columns = table.get("columns")
        if not isinstance(columns, list) or not 1 <= len(columns) <= 16:
            raise ValueError("Expected 1–16 table columns.")
        for col in columns:
            keys(col, ["name", "output_key", "data_type", "required"])
            key(col.get("name"))
            key(col.get("output_key", col["name"]))
            if col.get("data_type", "string") not in TYPES:
                raise ValueError("Unsupported column type.")
    Blueprint.from_dict(data)
    return data


def preview_legacy(raw, samples, catalog):
    data = validate_legacy(raw, catalog)
    candidate = candidate_from_blueprint(data, Path("session"))
    others = [c for c in catalog if c.blueprint_id != candidate.blueprint_id]
    router = InvoiceClassifier([*others, candidate])
    for doc in samples:
        if router.classify(doc, doc["source_file"]).blueprint_id != candidate.blueprint_id:
            raise ValueError("The imported template does not uniquely match its sample.")
    results = [ExtractionEngine().extract(doc, data) for doc in samples]
    if not results or not all(r["metadata"]["fields_extracted"] for r in results):
        raise ValueError("Preview must extract fields from every sample.")
    return data, results, content_hash([data, [d["metadata"]["sha256"] for d in samples]])
