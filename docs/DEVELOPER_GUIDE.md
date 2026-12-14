# Running and extending the extractor

Start with the [quickstart](../README.md). Python imports resolve through the src-layout package installed with pip. The core install needs pypdf for normalization. Install the app extra for Streamlit and Pydantic and the dev extra for tests, corpus rendering and browser recording. The tested environment is listed in requirements-tested.txt. Install Ollama and pull the model locally for generation.

```sh
ollama pull qwen2.5:7b-instruct
python -m streamlit run src/gui/streamlit_app.py
```

Use a running local Ollama instance at port 11434. Set DDE_OLLAMA_PORT to select another loopback port and DDE_OLLAMA_MODEL to select an installed tag. The adapter records the exact digest returned by the local tags endpoint. An absent model or failed generation leaves authoring available through manual mapping. The extraction view has no dependency on a running model. The prompt version line-mapping-2 and the closed Pydantic schema are in src/blueprint_authoring/ollama.py and profile.py. [Ollama structured output API](https://docs.ollama.com/capabilities/structured-outputs)

## Walkthrough

1. Start in **Extract documents**. Upload the five PDFs in [incoming](../examples/invoices/incoming), classify them and extract the four known invoices. The unrecognized weaving invoice stays unknown.
2. For the two valid invoices compare the source-line text, amount, currency and charge against the PDF. For the press mismatch compare USD 231.00 printed with USD 221.00 expected. For the French missing-number case check that the reference is absent and the total still balances.
3. To test an approved batch, explicitly confirm the evidence and click **Approve result** on a valid invoice. Reopen the downloaded JSON and inspect the source digest and field trace. CSV contains the extracted fields and ZIP contains individual JSON records.
4. To inspect a built-in mapping, open **Author blueprint** with the matching PDF from [authoring](../examples/invoices/authoring). Import the corresponding JSON from [mappings](../examples/invoices/mappings), click **Load configuration**, then **Validate and preview**. The compiled versions in [catalog](../examples/invoices/catalog) are read-only at startup. New supplier layouts can be authored and activated in the session.
5. To render the fictional PDFs again, run `python examples/invoices/generate.py`. The printed transactions are fixed examples. ReportLab records the actual generation time, so regenerated PDF byte hashes can differ.

Active recipes and raw uploads belong to the session. No server-side registry is loaded from user filenames. To reload a recipe, import it with representative samples, inspect the evidence and activate again. Imported recipes reference first-sample line numbers, so choose a matching representative sample or remap the lines. Legacy imports use the bounded schema in legacy.py, preview and a separate activation control. Legacy results are available as diagnostic JSON.

## Review duplicates and rejected invoices

Classified records, results, and approvals stay in the session when you switch views or add another batch. Use **Remove record** in an invoice panel to delete that record and any approval it holds. The upload picker only stages files for classification. To bring back a removed invoice, select the file again and classify it as a new upload. **Clear session** resets the entire workspace.

An identical upload produces a warning as soon as it is classified. Retain the first copy or remove it to review the next one. Extract both versions of a possible business duplicate to compare the supplier, invoice reference and printed amounts. Remove the incorrect or superseded upload to resolve the conflict. A previously approved record becomes exportable again when its binding is still valid and the conflict is gone. An unsupported or unknown upload has routing or parser evidence in the extraction view.

For an offline onboarding walkthrough, upload `INV-701.pdf` and `INV-700.pdf` from the [Embruns development corpus](../evaluation/corpus/development), then load [the Embruns mapping](../examples/embruns.json). Validate the preview, confirm the source labels and activate. In the extraction view, compare [INV-702](../evaluation/corpus/valid/INV-702.pdf) with [INV-703](../evaluation/corpus/edge/INV-703.pdf). For model-assisted onboarding use **Generate with local model** in place of the import and verify all labels and headings against the samples before activation.

## Verification

```sh
python -m pytest -q
python -m evaluation.run
python -m evaluation.trial
python tools/browser_demo.py --out portfolio-output/smoke
python tools/browser_demo.py --manual-entry --out portfolio-output/manual-entry
python tools/browser_demo.py --live --out portfolio-output
```

The browser commands reproduce the separate Embruns evaluation demonstration. The trial and sealed evaluation require a full Git clone for the historical baseline catalog. Run the trial only with the chosen model installed. It uses the two development invoices per layout, saves each attempt to outputs/trials.json and never reads held-out documents. The evaluation replays the published proposals and explicit reviewer edits. The harness checks manifest/PDF hashes before extraction and writes per-case results. Re-running evaluation regenerates observed times, review IDs and the sample export. Rebuilding fixtures uses python -m evaluation.build_corpus. Changes to data or expected labels require a separate review and seal.

GitHub Actions runs pytest and the sealed evaluation on Windows and Ubuntu with Python 3.13. The reference job uses pinned pypdf 7.3.1 and the compatibility job uses 6.21.4. A replay passes only when both reviewed catalogs meet all gates in the [evaluation guide](EVALUATION.md). The interactive browser walkthrough was exercised on Windows 11. On Windows the browser runner uses installed Edge. On Linux/macOS install Playwright Chromium with python -m playwright install chromium. For recording also install the Playwright FFmpeg binary with python -m playwright install ffmpeg. The live recorder starts a dedicated loopback model service and Streamlit subprocess, verifies downloads and stops the owned model service before processing the runtime files. Output and captures go in the gitignored portfolio-output folder. Configuration and human-review controls remain accessible in normal sessions. The scripted demonstration drives those controls as an automated operator.

## Adding a layout or field

For another layout with the same field meanings, author a new configuration using development PDFs. For a new field, define its canonical path, type and required status in the profile, add its financial role when applicable, and add independent ledger labels and negative tests. Keep new deterministic strategies in the generic engine, tested on normalized documents. Restrict generated rules to grounded source literals. Add new routing anchors only after checking competing templates.

For a missing value inspect the normalized page and line, printed delimiter, adjacent line number and normalization options. For a blocked balance inspect each operand and its currency before reviewing the total. For an ambiguous route inspect competing templates and revise their permanent headings on development data. Use diagnostic exports to inspect legacy fallback behavior. Do not treat a field confidence score as measured accuracy.
