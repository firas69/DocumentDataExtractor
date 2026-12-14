"""Load the measured baseline catalog from the pre-migration revision in local Git."""
from io import BytesIO
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

from classification.invoice_classifier import candidate_from_blueprint

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "0ca0cebe6150de2adcc862d2c42ad6bdfc9acd39"


def historical_catalog():
    try:
        archive = subprocess.run(
            ["git", "archive", "--format=zip", f"{BASELINE}:test_files/blueprints"],
            cwd=ROOT, check=True, capture_output=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(
            f"The historical evaluation requires Git and revision {BASELINE}. "
            "Use a full clone, or fetch the missing history before evaluating."
        ) from exc
    with ZipFile(BytesIO(archive.stdout)) as files:
        return [
            candidate_from_blueprint(json.loads(files.read(name)), Path(name))
            for name in sorted(files.namelist()) if name.endswith(".json")
        ]
