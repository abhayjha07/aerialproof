"""Indian diagnostics, isolated from training, calibration and promotion."""

import json
from pathlib import Path

ROOT = Path("dist/india")
DOCS = Path("docs/evaluation/india")


def read(path):
    return json.loads(path.read_bytes())
