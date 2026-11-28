import json
import shutil
from pathlib import Path

import pytest

from three_way_match import dataset


def case_row(case_id, grn="documents/{c}/GRN-1.jpg", dup=""):
    gt = {"purchase_order": {"po_number": "PO-1"}, "invoice": {"invoice_number": "INV-1"}}
    return {
        "case_id": case_id, "split": "train", "scenario": "exact_match", "tolerance_verdict": "APPROVED",
        "po_file": f"documents/{case_id}/PO-1.pdf", "grn_file": grn.format(c=case_id) if grn else "",
        "invoice_file": f"documents/{case_id}/INV-1.docx", "duplicate_invoice_file": dup,
        "ground_truth_json": json.dumps(gt), "extra_field_we_ignore": 1,
    }


@pytest.fixture
def hub(tmp_path, monkeypatch):
    """A fake Hugging Face: files come from a local 'remote' folder, and every download is counted."""
    remote, local = tmp_path / "remote", tmp_path / "local"
    calls = []

    def fake_download(repo_id, filename, repo_type, local_dir):
        calls.append(filename)
        target = Path(local_dir) / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(remote / filename, target)
        return str(target)

    monkeypatch.setattr(dataset, "hf_hub_download", fake_download)
    monkeypatch.setattr(dataset, "DATASET_DIR", local)

    def put(name, content=b"x"):
        path = remote / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    return put, calls


def test_load_cases_parses_records(hub):
    put, _ = hub
    rows = [case_row("CASE_0001"), case_row("CASE_0002", grn="")]
    put("data/cases_train.jsonl", "\n".join(json.dumps(r) for r in rows).encode())
    cases = dataset.load_cases("train")
    assert [c.case_id for c in cases] == ["CASE_0001", "CASE_0002"]
    assert cases[1].grn_file is None
    assert cases[0].duplicate_invoice_file is None
    assert cases[0].ground_truth["invoice"]["invoice_number"] == "INV-1"


def test_fetch_case_files_maps_roles(hub):
    put, _ = hub
    case = dataset.CaseRecord.from_row(case_row("CASE_0003", grn=""))
    put(case.po_file)
    put(case.invoice_file)
    files = dataset.fetch_case_files(case)
    assert set(files) == {"purchase_order", "invoice"}
    assert files["invoice"].name == "INV-1.docx"


def test_fetch_case_files_skips_existing(hub):
    put, calls = hub
    case = dataset.CaseRecord.from_row(case_row("CASE_0004"))
    for name in (case.po_file, case.grn_file, case.invoice_file):
        put(name)
    dataset.fetch_case_files(case)
    dataset.fetch_case_files(case)
    assert sorted(calls) == sorted([case.po_file, case.grn_file, case.invoice_file])
