"""Session-owned activation, document review and export boundaries."""
import csv
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
from unicodedata import normalize
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

from classification import InvoiceClassifier
from classification.invoice_classifier import candidate_from_blueprint
from extraction_engine import ExtractionEngine
from extraction_engine.integrity import content_hash, path_value
from normalizer import normalize_pdf_bytes, PdfNormalizationError
from .legacy import preview_legacy
from .profile import Configuration, PROFILE, REQUIRED, preview


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class Session:
    def __init__(self, builtins=()):
        self.builtins = list(builtins)
        self.active = {}
        self.records = {}

    @property
    def catalog(self):
        return [*self.builtins, *[candidate_from_blueprint(v["blueprint"], Path("session"))
                                  for v in self.active.values()]]

    def activate(self, config: Configuration, samples, fingerprint: str, reason: str, provenance: dict):
        checked = preview(config, samples, self.catalog)
        if checked.issues or checked.fingerprint != fingerprint or not reason.strip():
            raise ValueError("Approval requires the current successful preview and a review reason.")
        bp = checked.blueprint
        key = bp["blueprint_id"]
        if key in {c.blueprint_id for c in self.builtins}:
            raise ValueError("Built-in template identity is reserved.")
        previous = self.active.get(key)
        if previous and previous["config"].get("name") != config.name:
            raise ValueError("This name resolves to an existing template identity. Choose a distinct name.")
        if previous and previous["fingerprint"] == fingerprint:
            return self.active[key]
        self.active[key] = dict(blueprint=bp, config=config.model_dump(by_alias=True), fingerprint=fingerprint,
                                blueprint_hash=content_hash(bp), sample_hashes=checked.sample_hashes,
                                approved_at=timestamp(), reason=reason, provenance=dict(provenance))
        for record in self.records.values():
            if record["document"]:
                self.classify(record)
        return self.active[key]

    def activate_legacy(self, raw, samples, fingerprint, reason):
        data, _, stamp = preview_legacy(raw, samples, self.catalog)
        if fingerprint != stamp or not reason.strip():
            raise ValueError("Review the current legacy preview before activation.")
        candidate = candidate_from_blueprint(data, Path("session"))
        if any(c.blueprint_id == candidate.blueprint_id for c in self.catalog):
            raise ValueError("That template identity is already active.")
        self.active[candidate.blueprint_id] = dict(blueprint=data, config=data, fingerprint=stamp,
                                                   reason=reason, approved_at=timestamp(), blueprint_hash=content_hash(data))
        for record in self.records.values():
            if record["document"]:
                self.classify(record)

    def upload(self, name: str, data: bytes):
        key = uuid4().hex
        record = dict(id=key, name=Path(name).name, digest=sha256(data).hexdigest(), document=None,
                      state="uploaded", approval=None, result=None, route=None)
        self.records[key] = record
        try:
            record["document"] = normalize_pdf_bytes(data, name)
            self.classify(record)
        except PdfNormalizationError as exc:
            record.update(state="unsupported", error=str(exc))
        return record

    def remove(self, key):
        del self.records[key]

    def duplicate_issues(self, record, *, for_approval=False):
        others = [other for other in self.records.values() if other["id"] != record["id"]]
        copies = [other for other in others if other["digest"] == record["digest"]]
        issues = []
        first_copy = next(r for r in self.records.values() if r["digest"] == record["digest"])
        if copies and (not for_approval or first_copy["id"] != record["id"]):
            name = copies[0]["name"]
            issues.append(f"Identical PDF content also uploaded as {name!r}. Only the first upload can be approved.")
        identity = invoice_identity(record)
        if identity:
            amounts = (record["result"]["extracted_data"].get("amounts") or {})
            for other in others:
                if other["digest"] == record["digest"] or invoice_identity(other) != identity:
                    continue
                other_amounts = other["result"]["extracted_data"].get("amounts") or {}
                conflicts = [
                    f"{field}: {value['currency']} {value['amount']} vs "
                    f"{other_amounts[field]['currency']} {other_amounts[field]['amount']}"
                    for field, value in amounts.items()
                    if isinstance(value, dict) and isinstance(other_amounts.get(field), dict)
                    and value != other_amounts[field]
                ]
                message = f"Potential duplicate invoice in {other['name']!r}: same supplier and invoice number."
                if conflicts:
                    message += " Conflicting amounts (" + ", ".join(conflicts) + ")."
                issues.append(message + " Remove the conflicting upload to continue.")
        return issues

    def classify(self, record):
        route = InvoiceClassifier(self.catalog).classify(record["document"], record["name"])
        record.update(route=route, state=route.status, result=None, approval=None)

    def extract(self, key):
        record = self.records[key]
        self.classify(record)
        record['extraction_id'] = uuid4().hex
        route = record["route"]
        if route.status != "known":
            raise ValueError("Extraction requires a unique known template.")
        try:
            result = ExtractionEngine().extract(record["document"], route.blueprint)
        except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
            record.update(state="failed", error=str(exc))
            return record
        record["result"] = result
        record["state"] = "needs review" if self.blockers(record) else "pending approval"
        return record

    def blockers(self, record):
        result = record["result"]
        if not result or record["route"].blueprint.get("profile") != PROFILE:
            return ["Legacy or unavailable evidence. Diagnostic review only."]
        issues = [w["message"] for w in result["warnings"]]
        if result["metadata"]["balance_check"] != "evaluated":
            issues.append("The financial balance has not been verified.")
        for key in REQUIRED:
            trace = result["field_trace"].get(key, {})
            if not trace.get("source") or trace.get("status") != "present":
                issues.append(f"Required source evidence missing for {key}.")
        return issues

    def _binding(self, record):
        return content_hash([record["id"], record["name"], record["digest"], record["result"],
                             sorted(content_hash(c.blueprint) for c in self.catalog)])

    def approve(self, key, confirmed: bool, reason=""):
        record = self.records[key]
        if record["state"] != "pending approval" or not confirmed or self.blockers(record):
            raise ValueError("Approval requires verified values, source confirmation and a passing balance.")
        duplicates = self.duplicate_issues(record, for_approval=True)
        if duplicates:
            raise ValueError(" ".join(duplicates))
        record.update(state="approved", approval=dict(binding=self._binding(record), at=timestamp(), reason=reason))

    def approved(self):
        rows = []
        digests = set()
        identities = set()
        for r in self.records.values():
            if r["state"] != "approved":
                continue
            if not r["approval"] or self.blockers(r) or r["approval"]["binding"] != self._binding(r):
                raise ValueError("Stale approval. Reclassify and review.")
            identity = invoice_identity(r)
            if r["digest"] in digests or identity in identities:
                raise ValueError("Duplicate approvals detected. Remove the duplicate uploads and review again.")
            digests.add(r["digest"])
            if identity:
                identities.add(identity)
            if self.duplicate_issues(r, for_approval=True):
                continue
            rows.append(dict(record_id=r["id"], source_sha256=r["digest"], source_file=r["name"],
                             review_state="approved", review=r["approval"], **r["result"]))
        return rows

    def export(self, kind):
        rows = self.approved()
        if not rows:
            raise ValueError("No approved documents.")
        if kind == "json":
            return json.dumps(rows, ensure_ascii=False, indent=2).encode()
        if kind == "zip":
            buffer = BytesIO()
            with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
                for row in rows:
                    archive.writestr(row["record_id"] + ".json", json.dumps(row, ensure_ascii=False, indent=2))
            return buffer.getvalue()
        if kind != "csv":
            raise ValueError("Unsupported export format.")
        output = StringIO(newline="")
        flat = []
        for row in rows:
            meta = {key: row[key] for key in ("record_id", "source_file", "source_sha256", "review_state", "blueprint_id")}
            meta.update(blueprint_version=row["metadata"]["blueprint_version"], warnings=json.dumps(row["warnings"]))
            for key, trace in row["field_trace"].items():
                val = trace["value"]
                if isinstance(val, dict):
                    from decimal import Decimal
                    meta[key] = Decimal(val["amount"])
                    meta[key + ".currency"] = val["currency"]
                else:
                    meta[key] = val
            flat.append(meta)
        writer = csv.DictWriter(output, fieldnames=list(dict.fromkeys(k for r in flat for k in r)))
        writer.writeheader()
        for row in flat:
            writer.writerow({k: csv_cell(v) for k, v in row.items()})
        return output.getvalue().encode("utf-8-sig")


def invoice_identity(record):
    result = record["result"]
    if not result or record["route"].blueprint.get("profile") != PROFILE:
        return None
    data = result["extracted_data"]
    values = [path_value(data, key) for key in ("supplier.name", "invoice.invoice_number")]
    if all(isinstance(value, str) and value.strip() for value in values):
        return tuple(" ".join(normalize("NFC", value).casefold().split()) for value in values)
    return None


def csv_cell(value):
    if isinstance(value, str) and (value.lstrip().startswith(("=", "+", "-", "@")) or
                                   value.startswith(("\t", "\r", "\n"))):
        return "'" + value
    return value
