"""Literal, page-local extraction and explicit scalar normalization."""
import re
from datetime import date
from decimal import Decimal

from .models import BlueprintField, FieldExtraction, NormalizedDocument
from .warnings import ExtractionWarning


def extract_literal(document: NormalizedDocument, field: BlueprintField) -> FieldExtraction:
    hits = []
    labels = {label.casefold() for label in field.possible_labels}
    for page in document.pages:
        by_number = {line.line_number: line for line in page.lines}
        for line in page.lines:
            label, delimiter, tail = line.text.partition(":")
            if label.strip().casefold() not in labels:
                continue
            value_line = line
            value = None
            if field.extraction["position"] == "inline" and delimiter:
                value = tail.strip()
            elif field.extraction["position"] == "next" and not tail.strip():
                value_line = by_number.get(line.line_number + 1)
                if value_line and ":" not in value_line.text and value_line.text.strip().casefold() not in field.extraction.get("reserved", []):
                    value = value_line.text.strip()
            hits.append((value, page.page_number, line, value_line))
    result = FieldExtraction(None, None, "literal_label", candidates=len(hits))
    if len(hits) > 1:
        result.warnings.append(ExtractionWarning("ambiguous_field", "Multiple matching label lines", field=field.output_key))
    if len(hits) == 1:
        value, page_no, label_line, value_line = hits[0]
        result.label_found = True
        result.value = result.raw_value = value or None
        result.source = dict(page=page_no, label_line=label_line.line_number,
                             line=value_line.line_number if value_line else None,
                             text=value_line.text if value_line else None, label_text=label_line.text)
    return result


def normalize_strict(value, data_type, policy):
    if value is None:
        return None, []
    text = str(value).strip()
    code = policy["currency"]
    try:
        if data_type == "date":
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
                raise ValueError
            return date.fromisoformat(text).isoformat(), []
        if data_type == "currency_code":
            if text != code:
                raise ValueError
            return text, []
        if data_type == "money":
            separator = policy["decimal"]
            pattern = rf"(?:(?P<prefix>{code}) )?(?P<number>-?\d{{1,12}}(?:{re.escape(separator)}\d{{2}})?)(?: (?P<suffix>{code}))?"
            match = re.fullmatch(pattern, text)
            if not match or (match["prefix"] and match["suffix"]):
                raise ValueError
            amount = Decimal(match["number"].replace(separator, "."))
            return {"amount": format(amount, ".2f"), "currency": code}, []
        if not text or len(text) > 160 or not text.isprintable():
            raise ValueError
        return text, []
    except ValueError:
        return None, [ExtractionWarning("invalid_value", f"Printed value {text!r} conflicts with the selected {data_type} policy")]
