# Document Data Extractor

Document Data Extractor turns text-based supplier PDFs into reviewable JSON and CSV. A reviewer defines a supplier’s layout once, using sample invoices and an optional local Ollama model. For each incoming PDF, the app reads the text, selects an active blueprint, and extracts values with their source lines. Only reviewed, approved records can be exported.

The app starts with two reviewed mappings for fictional suppliers. Brindle Orbit Press bills print work in USD and adds freight. Papier Brumelune bills bookbinding in EUR and deducts a discount. Both layouts produce source-line evidence for each field.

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

## Try the review workflow

Open **Extract documents**, upload the five [incoming sample PDFs](examples/invoices/incoming), and choose **Classify uploads**. Choose **Extract** on each known invoice.

| PDF | What the reviewer should see |
| --- | --- |
| [English valid](examples/invoices/incoming/press-valid.pdf) | USD 125.00 + 10.00 tax + 6.50 freight = **141.50**. Pending approval. |
| [French valid](examples/invoices/incoming/reliure-valid.pdf) | EUR 160,00 + 32,00 TVA − 12,00 remise = **180,00**. Pending approval. |
| [Total mismatch](examples/invoices/incoming/press-mismatch.pdf) | USD 231.00 printed, USD 221.00 expected. Export blocked. |
| [Missing invoice number](examples/invoices/incoming/reliure-missing.pdf) | The EUR 58,00 total balances. The missing required identifier blocks export. |
| [Unknown layout](examples/invoices/incoming/unknown.pdf) | Neither mapping matches. The app abstains before extraction. |

Compare the source lines with the valid PDFs. After you explicitly approve a record, it becomes available for JSON, CSV, or ZIP download. To inspect how the templates were built, open **Author blueprint** and pair an [authoring PDF](examples/invoices/authoring) with its [editable mapping](examples/invoices/mappings). [Walkthrough and optional Ollama setup](docs/DEVELOPER_GUIDE.md)

## Use the engine from Python

Run this example from the repository root after installing the package. The engine takes normalized JSON and a blueprint. It returns extracted fields, confidence scores, warnings, source evidence, and version metadata.

```python
import json
from pathlib import Path
from extraction_engine import ExtractionEngine
from normalizer import normalize_pdf_file

samples = Path("examples/invoices")
result = ExtractionEngine().extract(
    normalized_document=normalize_pdf_file(samples / "incoming/press-valid.pdf"),
    blueprint=json.loads((samples / "catalog/press.json").read_bytes()),
)
print(result["extracted_data"]["invoice"]["invoice_number"])
```

## Verify and explore

```sh
python -m pytest -q
python -m evaluation.run
```

On a separate sealed corpus spanning two other synthetic supplier layouts, both manual and reviewed model templates routed **12/12 valid invoices**, matched **60/60 required values**, and allowed **0/9 edge cases** through the export gate. Extraction made zero model calls. These measurements cover single-page English and French text invoices with stable labels. Scans, handwriting, and unseen layout structures are outside the study. [Results and limitations](docs/EVALUATION.md)

| Where to look | What it does |
| --- | --- |
| [PDF normalizer](src/normalizer) and [classifier](src/classification) | Read PDF text and select a blueprint or abstain. |
| [Extraction engine](src/extraction_engine/engine.py) | Apply the selected blueprint to normalized JSON. |
| [Blueprint authoring](src/blueprint_authoring) and [Streamlit app](src/gui/streamlit_app.py) | Draft and activate mappings, review evidence, and approve exports. |
| [Architecture](docs/ARCHITECTURE.md) and [test suite](tests) | Trace the contracts and see covered layouts and failure cases. |

Released under the [MIT License](LICENSE).
