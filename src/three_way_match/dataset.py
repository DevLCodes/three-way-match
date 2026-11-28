"""Access the DevLCodes three-way matching dataset on Hugging Face: case records and their document files."""

import json
from pathlib import Path

from huggingface_hub import hf_hub_download
from pydantic import BaseModel

REPO = "DevLCodes/three-way-matching-dataset"
DATASET_DIR = Path("data/dataset")

# Dataset column -> pipeline role. A missing role (no receipt, no duplicate) is left out.
ROLE_COLUMNS = {
    "purchase_order": "po_file",
    "goods_receipt": "grn_file",
    "invoice": "invoice_file",
    "duplicate_invoice": "duplicate_invoice_file",
}


class CaseRecord(BaseModel):
    case_id: str
    split: str
    scenario: str
    tolerance_verdict: str
    po_file: str
    grn_file: str | None
    invoice_file: str
    duplicate_invoice_file: str | None
    primary_discrepancy_note: str | None = None
    ground_truth: dict

    @classmethod
    def from_row(cls, row: dict) -> "CaseRecord":
        """Build from one jsonl row: empty strings mean 'no such file', and the ground truth arrives as a JSON string."""
        fields = {name: row.get(name) or None for name in cls.model_fields if name != "ground_truth"}
        return cls(**fields, ground_truth=json.loads(row["ground_truth_json"]))


def _download(filename: str) -> Path:
    """Download one repo file into DATASET_DIR, unless it's already there."""
    local = DATASET_DIR / filename
    if not local.exists():
        hf_hub_download(REPO, filename, repo_type="dataset", local_dir=DATASET_DIR)
    return local


def load_cases(split: str) -> list[CaseRecord]:
    path = _download(f"data/cases_{split}.jsonl")
    return [CaseRecord.from_row(json.loads(line)) for line in path.read_text().splitlines() if line.strip()]


def fetch_case_files(case: CaseRecord) -> dict[str, Path]:
    """Download a case's documents, keyed by role."""
    return {
        role: _download(name)
        for role, column in ROLE_COLUMNS.items()
        if (name := getattr(case, column))
    }
