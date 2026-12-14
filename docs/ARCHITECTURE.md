# How a reviewed blueprint becomes an export

```mermaid
flowchart LR
  A[Sample PDFs] --> N[PDF normalizer]
  N --> M[Local mapping proposal or manual editor]
  M --> C[Profile compiler]
  C --> P[Sample routing and extraction preview]
  P --> H[Reviewer activates version]
  H --> R[Session catalog]
  I[Incoming PDF] --> J[Normalize and classify]
  R --> J
  J --> E[ExtractionEngine]
  E --> V[Field evidence and financial checks]
  V --> Q[Document review]
  Q --> X[Approved export]
```

## Authoring

The Streamlit author view passes one or two single-page samples through `normalize_pdf_bytes`. pypdf preserves the original one-based page and line numbers before dropping blank lines. The normalizer limits each file to 5 MiB, 20 pages and 100,000 extracted characters. It rejects encrypted files and any textless page. These are application limits after opening the PDF. This local POC provides no process-level resource isolation for the parser.

`blueprint_authoring/ollama.py` sends numbered text, profile paths, types and required flags to loopback Ollama. Sample filenames, hashes and held-out cases stay outside the request. It supplies a closed JSON schema via the format parameter, temperature zero, a 4,096-token context and an 800-token output cap. A time limit and bounded response read constrain each HTTP request. The final prompt constrains heading references to recurring standalone candidates. Pydantic validates the returned document. The model can select only source line numbers. It has no tool interface.

`blueprint_authoring/profile.py` resolves those references. The first sample is the reference for the editor. Each canonical field occurs once. Zero represents an absent optional field. For each nonzero reference the compiler takes the literal printed label before the first colon. The position comes from the presence of a printed value on that line. A bare label selects the next original line on the same page. Two to four unique recurring printed headings become routing anchors. The heading filter uses only sample text. Renaming the same PDF changes its display name and document ID, while the eligible headings, compiled blueprint, and preview fingerprint stay stable. Names and layout version IDs come from deterministic code. Every mapped field must have a usable value on every preview sample, and each sample must route uniquely. A reviewer checks semantic identity, value placement, anchors and absent charges. Schema validation alone cannot decide whether a printed label means tax.

`workflow.Session.activate` reruns preview and compares its fingerprint, which covers the configuration, ordered sample byte digests and compiled blueprint. The session records the reason, timestamp, original proposal and exact rule hash. A changed template triggers reclassification of prior records and clears extraction and approval. Built-ins stay read-only. Approved configuration downloads contain the editable recipe. Import requires samples and a fresh preview. Session reset clears active imports and run data.

## Routing and extraction

`classification/invoice_classifier.py` ranks the entire catalog. A compiled invoice requires all whole-line anchors, case folded with whitespace collapsed. Missing any anchor gives that candidate zero. A high-scoring runner-up within 0.10 produces ambiguity. A compiled invoice whose anchors match on multiple pages is unsupported. Legacy scores use keyword, required label, table and optional label coverage weighted 0.35, 0.35, 0.20 and 0.10, with a 0.05 bonus for three matched categories. With no layout keywords the remaining weights are 0.55, 0.30 and 0.15. The legacy threshold is 0.65 or a score of at least 0.60 with three reasons and a 0.10 margin. Candidate scores and matched/missing anchors are diagnostic heuristics.

`ExtractionEngine.extract(normalized_document, blueprint)` parses normalized dictionaries through the existing dataclasses, dispatches field and table strategies, normalizes values, validates them and nests dot paths. Its inputs contain neither PDF bytes nor a model connection. Outputs include extracted_data, confidence, warnings, metadata and field_trace. Each literal field records raw and normalized values, page, label line, value line, source text, strategy and status. Duplicate labels produce ambiguity. Missing required values generate warnings. Legacy heuristics can search or infer across lines and have no guaranteed exact source location. They remain available for diagnostic extraction.

Both startup templates come from the manual authoring workflow. For Papier Brumelune, page 1 line 10 of the authoring sample reads `Net à régler: 112,00`. The compiler stores the literal label and comma decimal policy. Applying the same rule to the incoming valid invoice yields EUR 180.00 with that invoice’s own source line. The balance rule subtracts its printed discount. [Editable mapping](../examples/invoices/mappings/reliure.json) · [Compiled blueprint](../examples/invoices/catalog/reliure.json)

## Finances and approval

The bounded profile supports EUR and USD, exact ISO dates and ungrouped printed numbers with either no decimals or two decimals in the selected locale. Currency must appear separately and match the selected code. A printed money prefix/suffix must agree. Decimal strings preserve cents in JSON. A configured balance compares subtotal plus printed tax and shipping minus printed discounts to total, allowing at most 0.01 difference. Missing subtotal or another configured operand leaves the check unevaluated and blocks approval. Reviewers confirm unmapped optional charges are absent during activation. The strict profile omits tables. An independent five-row fictional table fixture exercises row boundaries, quantities, unit prices and subtotal reconciliation in the generic table parser. The historical PDF regression verifies the same five exact rows on pypdf 6.21.4 and 7.3.1. The parsers can split rows and summary amounts differently. The table strategy excludes a standalone amount immediately after a bare summary label while scanning a split-row table. The application installs pypdf 6.21.4 or later within the supported major lines, with 7.3.1 pinned for the reference environment.

Each upload receives a fresh UUID plus SHA-256 of the PDF bytes. Extraction creates a review record bound to the current result and active catalog. All warnings in the bounded profile block approval. A separate confirmation records source review. JSON, CSV and ZIP builders recheck eligibility and the content binding for every approved row. ZIP uses record UUIDs for entry names. CSV preserves numeric cells and quotes formula-like text with a leading apostrophe. JSON retains original text. Diagnostic JSON is explicitly identified as draft. User-provided strings are rendered through Streamlit controls and text APIs.

## Duplicate invoice review

Exact duplicates share a SHA-256 digest. Each upload remains visible with its own UUID, and only the first copy still in the session can be approved. Removing it makes the next copy eligible for review. Extracted invoices with different byte digests are potential business duplicates when both supplier and invoice reference match after Unicode normalization, case folding, and whitespace normalization. Conflicts report differing printed amounts and block approval until the reviewer removes an upload. An existing approval stays bound to its evidence, with export suspended while a business conflict remains. Reclassification or re-extraction clears the affected record's approval under the existing binding rules.

The workflow checks these rules during approval and again for JSON, CSV, and ZIP exports. Duplicate approved digests or business identities fail export validation. Unrelated approved records remain available when a duplicate conflict suspends another record.

## Technology choices

Keeping configuration generation outside the engine preserves offline operation and the audit trail from source line to output. Ollama's local structured-output interface and a small stdlib client avoid a hosted document transfer or new service dependency for runtime extraction. A Pydantic boundary restricts model outputs while retaining the original engine dataclasses and dictionary API. The existing text normalizer and classifier serve both preview and runtime. OCR, layout coordinates and arbitrary table synthesis would require different evidence and independent evaluation.

## Legacy contract inventory

| Area | Implemented behavior |
| --- | --- |
| Identity | blueprint_id or blueprint_metadata.blueprint_id, version or blueprint_version, document_family as a string or document_type/family object, blueprint_name for display. |
| Field dispatch | name, data_type, required, possible_labels, output_key, extraction_strategy as string or strategy_type object, extraction options. label_value and its split/reversed/summary aliases select label_neighbor. section_based, regex, symbol_or_code_detection and terms_based_inference select section_anchor, regex_pattern, currency_detection and terms_based. keyword_window and fallback_search are available. Unknown names use fallback_search for compatibility. |
| Field search | Label position, bounded search distance, section markers/end markers, max section lines, value pattern, fallback regex/pattern and inverted-order flags are consumed by individual strategies. Some original strategy branches contain family-specific heuristics. |
| Normalization and validation | Legacy type dispatch uses fixed parsers. String trim/collapse options and configured prefix removal on neighbor candidates are supported. Regex/pattern, required values, types and required columns are checked. Normalizer aliases and confidence formulas in legacy JSON are largely descriptive. |
| Tables | table_name, output_key, required, detection_strategy, header_keywords, start/end markers, columns and selected row_rules. header_keyword_and_row_pattern and detected_tables_from_normalizer select header_based. line_grouping_between_markers selects marker_based. Simple complete rows, stacked cells and separate description/value blocks are supported heuristically. |
| Ignored top-level hints | global_extraction_settings, confidence_scoring, validation_rules, data_normalization_rules, source_trace_requirements, normalizer_assumptions, warnings_and_fallback_behavior, versioning, maintainability_notes and output_mapping do not execute as instructions. Field/table fallback_strategy objects, location_hint, prose descriptions and confidence_rules do not establish runtime guarantees. |
| Other declarative hints | Field-specific accepted symbol lists, candidate_selection, search_scope, stop_words, special_handling, prefer_strong_total_labels, min/max/reject lists and table validation formulas do not define a general rule language. Stored options such as title_case, input_date_formats, default_currency_if_missing and decimal_separator_detection do not override fixed legacy parsers. |
| Untrusted imports | A strict recipe or bounded legacy subset is accepted. Arbitrary regex and nested executable configurations are excluded from new legacy uploads. The two startup blueprints use the authored invoice profile. |

The authored profile narrows the accepted grammar at the boundary. Direct callers of the historical engine API are responsible for supplying trusted blueprints. See [profile](../src/blueprint_authoring/profile.py), [legacy import validation](../src/blueprint_authoring/legacy.py) and [field dispatch](../src/extraction_engine/field_extractor.py).
