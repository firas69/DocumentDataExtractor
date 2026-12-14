# Evaluation

## Question and protocol

Can a reusable, reviewed mapping route and extract invoices with new values while withholding financially defective or unsupported files from export? The owner reviewed the labels and approved the [sealed manifest](../evaluation/seal.json). A SHA-256 check covers the manifest and all 26 PDFs. [Protocol](../evaluation/PROTOCOL.md) · [Source ledger and renderer](../evaluation/build_corpus.py) · [Case manifest](../evaluation/manifest.json)

Four development invoices comprise two examples from each of two fictional suppliers, Embruns in French/EUR and Copper Fern in English/USD. A fifth development PDF contains just one routing heading. The 12 valid held-out invoices have different references, dates and amounts. Nine edge PDFs cover a missing total, conflicting total, ambiguous date, conflicting currency, competing headings, unrelated text, another unknown layout, a blank page and corrupt bytes. The empty page represents textless input. The suite also exercises encrypted and partially textless PDFs. The expected ledger predates the extraction implementation. Model prompts contain only development line text and fixed profile definitions.

The measured baseline used the original three templates. The evaluation and development trial load those exact blueprint bytes from local Git revision `0ca0cebe6150de2adcc862d2c42ad6bdfc9acd39`. Use a full clone for replay. The app loads its two current sample templates independently. The published scores below refer to the sealed study.

### Sample coverage after the catalog change

The four old PDFs, their saved normalized JSON, three blueprints and nine variants were retired from the current tree. The exact bill-of-lading and bank-statement field/table outputs and the nine variants’ warning counts no longer have document-specific regression tests. A compatibility test reads the historical invoice and blueprint from Git and verifies all five printed rows. The generic field, table, currency, validator and legacy-import tests remain. A fictional five-row table now checks individual quantities, unit prices, totals and their sum. A separate classifier test exercises the close-score acceptance rule. The [new invoice tests](../tests/test_sample_invoices.py) use real PDF bytes and independent expectations for both languages, source-line evidence, missing and inconsistent values, unknown routing, and all three export gates.

## Measures

- **Routing** counts exact intended template identities over 12 valid documents. A known route to the wrong template earns zero.
- **Required fields** counts five paths per valid PDF, with 60 opportunities. Dates and trimmed identifiers use string equality. Money uses a canonical currency and two-decimal amount. Every approved document must also match printed subtotal and tax.
- **Rejection** requires the expected unknown, ambiguous or unsupported state. Each of four defective invoices must route correctly, trigger its specified issue code and remain ineligible.
- **Export integrity** checks every approved result against the sealed fields and correct page and line for all seven printed values. The evaluation reviewer is code comparing against the ledger. It reopens the JSON and ZIP contents and compares CSV record identities, amounts, and currencies against the sealed labels. The separate browser run also reopens the downloaded CSV amount and the individually archived JSON.
- **Runtime latency** measures PDF read, normalization, classification and extraction inside the local harness. It excludes user interaction, comparison and file export. A counter instruments the generation method during evaluation.

## Reproduce

```sh
python -m pytest -q
python -m evaluation.run
```

The hardened suite has 64 tests. The replay writes `outputs/evaluation/results.json` and a representative approved result. Both reviewed catalogs must route all 12 valid invoices, match all 60 required values and the seven printed fields per invoice, verify all evidence positions, match all five abstention states, detect all four defects, and reopen exactly 12 correct approvals across all formats. Every catalog must keep negative exports at zero. The replay aborts before any model inference attempt. Integrity failures remain active under `python -O`.

The committed snapshots preserve the original measurement and model provenance. Evaluation snapshots can be generated separately from the implementation commits. A replay reports current execution times and leaves the historical measurements intact. [Per-case results](../evaluation/results.json) · [Approved example](../examples/approved-result.json)

## Measured results

| Sealed evaluation | Existing catalog | Manual templates | Reviewed model templates |
| --- | ---: | ---: | ---: |
| Valid PDFs routed to the correct layout | 0/12 | 12/12 | 12/12 |
| Exact required field values | 0/60 | 60/60 | 60/60 |
| Valid PDFs with all seven printed values correct | 0/12 | 12/12 | 12/12 |
| Expected abstention state on routing/format controls | 4/5 | 5/5 | 5/5 |
| Defective invoices identified with the intended blocker | 0/4 | 4/4 | 4/4 |
| Negative PDFs eligible for export | 0/9 | 0/9 | 0/9 |
| Approved and reopened evaluation records | 0 | 12 | 12 |

The original catalog classified the competing-layout control as unknown. With both new templates active it classified that same PDF as ambiguous. Both reviewed catalogs achieved 12/12 for each required path, including date, identifier and currency, and zero false blocks on valid invoices. The evaluation logged zero generation calls across all three catalogs. The exact per-document processing times and machine environment are in results.json.

### Model and review measurements

Windows 11, Python 3.13.7, Intel Core Ultra 5 125U, 16,605,564,928 bytes of RAM and integrated Intel graphics. Ollama reported zero VRAM use for inference. The tested Q4_K_M model is qwen2.5:7b-instruct, digest `845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e`. The pre-change suite passed 21/21. Ollama was installed for this study.

| Development trial | Schema-valid drafts | Exact field selections | Ready to activate before review |
| --- | ---: | ---: | ---: |
| Initial prompt, three attempts per layout | 6/6 | 54/54 | 0/6 |
| Bounded heading candidates, three attempts per layout | 6/6 | 48/54 | 0/6 |
| Reviewed selections, one chosen draft per layout | 2/2 | 18/18 | 2/2 |

Every initial draft used a supplier field/value line as a heading. The compiler rejected each. With eligible heading lines supplied to the second prompt, all six drafts selected the correct headings, then mapped supplier.name to the heading on line 1. The printed legal name is on line 5 on both layouts. The three attempts for each layout produced the same selections. We retained the first, corrected that one field per layout against the development samples, and bound each correction to the original proposal hash. All six final-prompt raw proposals required correction before activation. The model contributed candidate headings and 48 of 54 correct field selections in that run. [Initial trial log](../evaluation/trials-initial.json) · [Second trial log](../evaluation/trials.json) · [Reviewed changes](../evaluation/reviews.json)

The first model request took 64.47 seconds including cold loading. The six second-prompt trials took 43.056, 22.090, 22.958, 36.490, 21.120 and 21.818 seconds, respectively. All six were under the 60-second warm target. Only this model size was benchmarked. In the separate recorded browser run the model action took 108.41 seconds including model loading and UI latency. Activation took 124.18 seconds from the start of that scripted onboarding sequence, including inspection pauses. The run made one live model call, corrected one field, stopped its private model server, and reopened an approved batch containing INV-702 alone.

The blank-form manual browser run took 18.712 seconds to activation and produced the same blueprint hash. Both measurements use a scripted reviewer with known development labels and include recording pauses. The manual-entry run and live run took place under different load conditions. Neither time represents an independent human operator. [Browser timing and export hashes](../evaluation/browser-runs.json) Mean held-out processing times in the published snapshot were 3.83 ms for the original catalog, 3.82 ms for manual templates and 4.53 ms for reviewed model templates.

## Interpretation

The layouts use the same field order, one page, clean text, stable printed labels and simple totals. The model can succeed on this task by identifying a small set of label lines. The trial cannot support a claim about changing field order, OCR, production document populations or general extraction accuracy. The original catalog measures coverage before adding these layouts. It contains no matching blueprint for either supplier. Manual and reviewed model mappings use the same compiler, financial policies, and deterministic extraction path and reached equivalent final results.

The browser operator and evaluation comparator are automated. The owner reviewed the sealed labels. Timed, independently observed human authoring and review were outside the collected measurements. No human time-saving or causal speedup is claimed.

## Technical defense

**What is reusable?** A model or reviewer selects printed label lines on development samples. The compiler stores the literal label, relative value position and normalization policy. Incoming invoice values and document filenames do not form extraction rules.

**How do you detect the wrong total?** The signed balance rule uses Decimal values at named nested paths and checks currency and operand availability. INV-703 preserves its printed EUR 1,250.00, emits numeric_inconsistency against EUR 1,200.00, and stays outside the approved batch.

**Why can the engine run offline?** Normalization produces page/line JSON. Classification and ExtractionEngine consume only document JSON and the activated blueprint. The live browser recorder shuts down its own model process before uploading the new valid and defective invoices.

**Could a valid proposal still be wrong?** Yes. Selecting a real line with the wrong business meaning satisfies the structural schema. The compiler checks grounding, the preview checks extraction and arithmetic, and the reviewer compares the displayed source to the canonical field. The evaluation independently measures exact field values.

**What does the confidence number tell an operator?** It summarizes strategy behavior and warnings. Correctness is measured separately against the source ledger. A high score cannot authorize export.
