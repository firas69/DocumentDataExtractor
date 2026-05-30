# Document Data Extractor

Document Data Extractor turns text-based supplier PDFs into reviewable JSON and CSV. A reviewer defines a supplier’s layout once, using sample invoices and an optional local Ollama model. For each incoming PDF, the app reads the text, selects an active blueprint, and extracts values with their source lines. Only reviewed, approved records can be exported.

**One example.** Invoice INV-702 prints a total of EUR 1,200 that matches its subtotal and tax. The reviewer can approve it. INV-703 prints EUR 1,250 for the same expected EUR 1,200. The app keeps the printed value, shows the EUR 50 discrepancy, and blocks export. [Valid PDF](evaluation/corpus/valid/INV-702.pdf) · [Discrepant PDF](evaluation/corpus/edge/INV-703.pdf) · [Approved JSON](examples/approved-result.json)

![Invoice review showing extracted values and their printed source lines](docs/assets/invoice-review.png)

## Run the app

From the repository root, create and activate a Python 3.13 virtual environment.

| Shell | Create | Activate |
| --- | --- | --- |
| Windows PowerShell | `py -3.13 -m venv .venv` | `.\.venv\Scripts\Activate.ps1` |
| Linux or macOS | `python3.13 -m venv .venv` | `. .venv/bin/activate` |

```sh
python -m pip install -c requirements-tested.txt -e ".[app,dev]"
python -m streamlit run src/gui/streamlit_app.py
```

To try the example offline, open **Author blueprint**. Upload [INV-701](evaluation/corpus/development/INV-701.pdf) first, then [INV-700](evaluation/corpus/development/INV-700.pdf). Load the [Embruns configuration](examples/embruns.json), validate the preview, and activate it. In **Extract documents**, classify and extract INV-702 and INV-703. Inspect their totals, approve INV-702, and download the approved batch. [Walkthrough and optional Ollama setup](docs/DEVELOPER_GUIDE.md)

## Use the engine from Python

Run this example from the repository root after installing the package. The engine takes normalized JSON and a blueprint. It returns extracted fields, confidence scores, warnings, source evidence, and version metadata.

```python
import json
from pathlib import Path
from extraction_engine import ExtractionEngine

fixtures = Path("test_files")
result = ExtractionEngine().extract(
    normalized_document=json.loads((fixtures / "normalized_documents/invoice_2_normalized.json").read_bytes()),
    blueprint=json.loads((fixtures / "blueprints/invoice_2_blueprint.json").read_bytes()),
)
print(result["extracted_data"]["invoice"]["invoice_number"])
```

## Verify and explore

```sh
python -m pytest -q
python -m evaluation.run
```

On a sealed synthetic corpus spanning two supplier layouts, both manual and reviewed model templates routed **12/12 valid invoices**, matched **60/60 required values**, and allowed **0/9 edge cases** through the export gate. Extraction made zero model calls. These measurements cover single-page English and French text invoices with stable labels. Scans, handwriting, and unseen layout structures are outside the study. [Results and limitations](docs/EVALUATION.md)

| Where to look | What it does |
| --- | --- |
| [PDF normalizer](src/normalizer) and [classifier](src/classification) | Read PDF text and select a blueprint or abstain. |
| [Extraction engine](src/extraction_engine/engine.py) | Apply the selected blueprint to normalized JSON. |
| [Blueprint authoring](src/blueprint_authoring) and [Streamlit app](src/gui/streamlit_app.py) | Draft and activate mappings, review evidence, and approve exports. |
| [Architecture](docs/ARCHITECTURE.md) and [test suite](tests) | Trace the contracts and see covered layouts and failure cases. |

Released under the [MIT License](LICENSE).
