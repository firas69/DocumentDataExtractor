from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

import streamlit as st

from blueprint_authoring.legacy import preview_legacy
from blueprint_authoring.ollama import Ollama
from blueprint_authoring.profile import Configuration, FIELDS, PROFILE, REQUIRED, preview, sample_lines
from blueprint_authoring.workflow import Session, timestamp
from classification import load_blueprints
from extraction_engine.integrity import content_hash
from normalizer import normalize_pdf_bytes

ROOT = Path(__file__).resolve().parents[2]


def author(state, client):
    st.header("Author an invoice blueprint")
    st.caption("Use one or two text-based invoices with stable printed labels. Tables and OCR are outside this profile.")
    files = st.file_uploader("Representative invoices", type="pdf", accept_multiple_files=True,
                             max_upload_size=5, key="samples")
    if not files:
        return
    if len(files) > 2:
        st.error("Choose at most two samples.")
        return
    docs = [normalize_pdf_bytes(f.getvalue(), f.name) for f in files]
    lines = sample_lines(docs[0])
    scope = content_hash([d["metadata"]["sha256"] for d in docs])
    if st.session_state.get("scope") != scope:
        st.session_state.scope = scope
        st.session_state.draft = None
        st.session_state.checked = None
    for i, doc in enumerate(docs):
        with st.expander(f"Sample {i + 1} · {Path(doc['source_file']).name}", expanded=i == 0):
            st.code("\n".join(f"P1 L{k:02d}   {v}" for k, v in sample_lines(doc).items()), language=None)
    st.selectbox("Field profile", [PROFILE])
    imported = st.file_uploader("Import a manual or approved invoice configuration", type="json", max_upload_size=1)
    if imported and imported.size <= 32_768:
        payload = json.loads(imported.getvalue())
        if isinstance(payload, dict) and ("blueprint_id" in payload or "blueprint_metadata" in payload):
            legacy_import(state, imported.getvalue(), docs)
            return
    if imported and st.button("Load configuration"):
        data = imported.getvalue()
        if len(data) > 32_768:
            raise ValueError("Configuration exceeds 32 KiB.")
        config = Configuration.model_validate_json(data)
        set_draft(config, {"method": "import"}, scope)
    cols = st.columns(2)
    if cols[0].button("Generate with local model", type="primary"):
        with st.spinner("Generating line mappings with Ollama…"):
            proposal = client.generate(docs)
        set_draft(None, {"method": "ollama", **client.events[-1]}, scope, proposal.model_dump(by_alias=True))
    if cols[1].button("Start manual mapping"):
        set_draft(None, {"method": "manual"}, scope)
    draft = st.session_state.get("draft")
    if not draft:
        return
    uid = draft["id"]
    defaults = draft["defaults"]
    proposal = defaults["proposal"]
    st.subheader("Review mappings")
    if draft["origin"]["method"] == "ollama":
        st.caption(f"Local draft generated in {draft['origin']['seconds']:.1f} s · {client.model}")
        with st.expander("Original model proposal"):
            st.download_button("Download original proposal", json.dumps(proposal, indent=2),
                               file_name="proposal.json", mime="application/json")
    name = st.text_input("Template name", defaults["name"], key=uid + "name")
    left, right = st.columns(2)
    currency = left.selectbox("Currency", ["EUR", "USD"], index=int(defaults["currency"] == "USD"), key=uid+"c")
    decimal = right.selectbox("Decimal separator", [",", "."], index=int(defaults["decimal"] == "."), key=uid+"d")
    st.caption("Dates must be printed as YYYY-MM-DD. Select static headings and printed label lines from sample 1.")
    def label(n):
        return f"L{n} · {lines.get(n, 'missing line')}" if n else "Absent"
    anchors = st.multiselect("Routing headings", list(lines), [x for x in proposal["anchors"] if x in lines],
                             format_func=label, key=uid+"a")
    mappings = {}
    options = [0, *lines]
    columns = st.columns(2)
    for i, path in enumerate(FIELDS):
        number = proposal["mappings"].get(path, 0)
        mappings[path] = columns[i % 2].selectbox(path, options, index=options.index(number) if number in options else 0,
                                                  format_func=label, key=uid+path)
    current = dict(name=name, currency=currency, decimal=decimal,
                   proposal=dict(profile=PROFILE, anchors=anchors, mappings=mappings))
    stamp = content_hash([current, scope, uid])
    if st.button("Validate and preview"):
        config = Configuration.model_validate(current)
        checked = preview(config, docs, state.catalog)
        st.session_state.checked = (stamp, checked)
    cached = st.session_state.get("checked")
    if cached and cached[0] == stamp:
        checked = cached[1]
        for result in checked.results:
            st.text(result["document_id"])
            show_trace(result)
        with st.expander("Preview evidence JSON"):
            st.download_button("Download sample previews", json.dumps(checked.results, ensure_ascii=False, indent=2),
                               file_name="sample-previews.json", mime="application/json")
        for issue in checked.issues:
            st.error(issue)
        installed_ids = {candidate.blueprint_id for candidate in state.builtins}
        if not checked.issues and checked.blueprint["blueprint_id"] in installed_ids:
            st.info("This name belongs to a read-only startup template. You can inspect the preview here.")
        elif not checked.issues:
            st.success("Preview passed on every sample.")
            reason = st.text_input("Activation reason", key=stamp+"reason")
            accept = st.checkbox("I checked the source labels, totals and absent charges.", key=stamp+"confirm")
            if st.button("Activate blueprint", disabled=not (accept and reason.strip()), key=stamp+"activate"):
                origin = dict(draft["origin"], draft_id=uid, created_at=draft["created_at"],
                              original_proposal=proposal, edited=proposal != current["proposal"])
                state.activate(checked.config, docs, checked.fingerprint, reason, origin)
                st.success(f"Active · {name} · {checked.blueprint['version']}")
    for item in state.active.values():
        st.download_button("Download configuration · " + item["config"].get("name", item["blueprint"]["blueprint_id"]),
                           json.dumps(item["config"], ensure_ascii=False, indent=2),
                           file_name=item["blueprint"]["blueprint_id"] + ".json", mime="application/json")


def legacy_import(state, raw, docs):
    st.caption("Legacy configuration · diagnostic extraction")
    scope = content_hash([raw.hex(), [d["metadata"]["sha256"] for d in docs]])
    if st.button("Preview legacy configuration"):
        _, results, stamp = preview_legacy(raw, docs, state.catalog)
        st.session_state.legacy_preview = (scope, results, stamp)
    cached = st.session_state.get("legacy_preview")
    if cached and cached[0] == scope:
        for result in cached[1]:
            st.json(result["extracted_data"], expanded=False)
        reason = st.text_input("Legacy activation reason", key=scope)
        if st.button("Activate legacy blueprint", disabled=not reason.strip()):
            state.activate_legacy(raw, docs, cached[2], reason)
            st.success("Legacy blueprint active for diagnostic extraction.")


def set_draft(config, origin, scope, proposal=None):
    defaults = config.model_dump(by_alias=True) if config else dict(
        name="", currency="EUR", decimal=",",
        proposal=proposal or dict(profile=PROFILE, anchors=[], mappings={k: 0 for k in FIELDS}))
    st.session_state.draft = dict(id=uuid4().hex, origin=origin, defaults=defaults, created_at=timestamp(), scope=scope)
    st.session_state.checked = None


def show_trace(result):
    rows = []
    for path, trace in result["field_trace"].items():
        source = trace["source"] or {}
        val = trace["value"]
        if isinstance(val, dict):
            val = f"{val.get('currency')} {val.get('amount')}"
        rows.append({"Field": path, "Value": val, "Printed evidence": source.get("text"),
                     "Location": f"P{source['page']} L{source['line']}" if source else "Unavailable"})
    st.dataframe(rows, hide_index=True, width="stretch")


def extract(state):
    st.header("Extract documents")
    # Keep classified file IDs even after record removal. The uploader can
    # retain a file after removal or reset its state when this view is hidden.
    bindings = st.session_state.setdefault("upload_bindings", {})
    files = st.file_uploader("Incoming PDFs", type="pdf", accept_multiple_files=True, max_upload_size=5,
                             key="incoming")
    st.caption("Classified records stay in this session. Use Remove record to delete one.")
    if st.button("Classify uploads", disabled=not files):
        if len(files) > 30:
            raise ValueError("Select at most 30 PDFs per batch.")
        for file in files:
            if file.file_id not in bindings:
                bindings[file.file_id] = state.upload(file.name, file.getvalue())["id"]
    for record in state.records.values():
        uid = record["id"]
        with st.container(border=True, key='record_'+uid):
            st.text(record["name"])
            st.write("Status", record["state"])
            st.button("Remove record", key=uid+"remove", on_click=state.remove, args=(uid,))
            for issue in state.duplicate_issues(record):
                st.warning(issue)
            if record.get("error"):
                st.error(record["error"])
                continue
            route = record["route"]
            with st.expander("Routing evidence"):
                st.json(route.to_dict(), expanded=False)
            if route.status != "known":
                st.info(route.reason)
                continue
            st.caption(f"{route.blueprint_id} · {route.to_dict()['version'] or 'legacy'}")
            if st.button("Extract", key=uid+"extract"):
                state.extract(uid)
                st.rerun()
            result = record["result"]
            if not result:
                continue
            show_trace(result)
            for issue in state.blockers(record):
                st.warning(issue)
            with st.expander("Extraction details and tables"):
                for key, value in result["extracted_data"].items():
                    if isinstance(value, list) and value:
                        st.dataframe(value, hide_index=True)
                st.json(result, expanded=False)
                st.download_button("Download diagnostic JSON", json.dumps(result, ensure_ascii=False, indent=2),
                                   file_name="draft-"+uid+".json", key=uid+"diagnostic")
            if record["state"] == "pending approval":
                confirm = st.checkbox("I verified the required values against the printed evidence.", key=record["extraction_id"]+"confirmed")
                if st.button("Approve result", key=uid+"approve", disabled=not confirm or bool(state.duplicate_issues(record, for_approval=True))):
                    state.approve(uid, confirm)
                    st.rerun()
    approved = state.approved()
    if approved:
        st.subheader(f"Approved export · {len(approved)}")
        for kind, mime in [("json", "application/json"), ("csv", "text/csv"), ("zip", "application/zip")]:
            st.download_button("Download approved " + kind.upper(), state.export(kind), "approved."+kind, mime=mime)


def main():
    st.set_page_config(page_title="Document Data Extractor", layout="wide")
    st.title("Document Data Extractor")
    if "workspace" not in st.session_state:
        st.session_state.workspace = Session(load_blueprints([ROOT / "examples/invoices/catalog"]))
        st.session_state.client = Ollama(model=os.environ.get("DDE_OLLAMA_MODEL", "qwen2.5:7b-instruct"),
                                         port=int(os.environ.get("DDE_OLLAMA_PORT", "11434")))
    state, client = st.session_state.workspace, st.session_state.client
    view = st.sidebar.radio("Workspace", ["Extract documents", "Author blueprint"])
    st.sidebar.metric("Active templates", len(state.catalog))
    st.sidebar.metric("Model calls this session", sum(e["calls"] for e in client.events))
    if st.sidebar.button("Clear session"):
        st.session_state.clear()
        st.rerun()
    try:
        if view == "Author blueprint":
            author(state, client)
        else:
            extract(state)
    except (ValueError, TypeError, RecursionError) as exc:
        st.error(str(exc))


if __name__ == "__main__":
    main()
