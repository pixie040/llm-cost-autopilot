import csv
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from app.classifier.dataset import (
    DatasetError, PromptRecord, approved_records, export_review, load_dataset,
    review_summary, validate_dataset, write_dataset,
)
from app.classifier.dataset_quality import diagnostics, export_calibration, fingerprint, validate_families
from scripts.build_dataset import ROOT, main


@pytest.fixture
def rows() -> list[PromptRecord]:
    return [
        PromptRecord("A", "Compare red and blue.", "comparison", "simple", "synthetic", "colors"),
        PromptRecord("B", "Compare red and blue paints for a damp room.", "comparison", "medium", "synthetic", "colors"),
        PromptRecord("C", "Compare quorum behavior under concurrent partitions.", "comparison", "complex", "synthetic", "quorum"),
        PromptRecord("D", "What is 2 plus 3?", "math", "simple", "synthetic", "sum"),
    ]


def _edit_review(path: Path, edits: dict[str, dict[str, str]]) -> None:
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        headers = reader.fieldnames
        contents = list(reader)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, headers)
        writer.writeheader()
        for row in contents:
            writer.writerow({**row, **edits.get(row["id"], {})})


def test_descriptor_and_association_counts(rows: list[PromptRecord]) -> None:
    result = diagnostics(rows, validate_dataset(rows))
    assert result["valid_records"] == 4
    assert result["word_statistics"]["simple"]["mean"] == 4.5
    assert result["verb_incidence"]["compare"] == {"simple": 1, "medium": 1, "complex": 1}
    assert result["format_incidence"]["question_mark"]["simple"] == 1
    assert result["character_bands"]["in_sample_majority_fraction"] == 0.5
    assert result["group_size_distribution"] == {2: 1, 1: 2}


def test_insufficient_samples(rows: list[PromptRecord]) -> None:
    empty = diagnostics([], validate_dataset([]))
    assert empty["character_bands"]["in_sample_majority_fraction"] is None
    single = diagnostics(rows[:1], validate_dataset(rows[:1]))
    assert single["word_statistics"]["simple"]["quartiles"] == [4, 4, 4]
    assert single["word_statistics"]["medium"]["quartiles"] is None


def test_fingerprint_uses_order_and_all_fields(tmp_path: Path, rows: list[PromptRecord]) -> None:
    path = tmp_path / "copy.csv"
    write_dataset(path, rows)
    expected = fingerprint(rows)
    assert fingerprint(load_dataset(path)) == expected
    assert fingerprint(list(reversed(rows))) != expected
    assert fingerprint([replace(rows[0], prompt=rows[0].prompt + " "), *rows[1:]]) != expected
    assert fingerprint([replace(rows[0], template_group="other"), *rows[1:]]) != expected


def test_canonical_manifest() -> None:
    report = json.loads((ROOT / "reports/dataset_quality.json").read_text(encoding="utf-8"))
    assert report["manifest"]["dataset_version"] == "m04-v2"
    assert report["baseline_comparison"]["manifest"]["dataset_version"] == "m04-v1"
    assert report["manifest"]["ordered_records_sha256"] == fingerprint(load_dataset(ROOT / "data/prompts.csv"))
    assert report["baseline_comparison"]["manifest"]["ordered_records_sha256"] == fingerprint(
        load_dataset(ROOT / "data/baseline/prompts.csv")
    )


def test_contrast_consistency(tmp_path: Path, rows: list[PromptRecord]) -> None:
    path = tmp_path / "families.json"
    entry = {"members": ["A", "B"], "type": "Type B", "rationale": "Additional criteria."}
    path.write_text(json.dumps({"colors": entry}), encoding="utf-8")
    assert validate_families(path, rows)["colors"] == entry
    with pytest.raises(DatasetError, match="tier pattern"):
        validate_families(path, [rows[0], replace(rows[1], tier="simple"), *rows[2:]])
    with pytest.raises(DatasetError, match="multi-record groups"):
        validate_families(path, [rows[0], replace(rows[1], template_group="other"), *rows[2:]])
    entry["type"] = "Type A"
    path.write_text(json.dumps({"colors": entry}), encoding="utf-8")
    with pytest.raises(DatasetError, match="tier pattern"):
        validate_families(path, rows)


def test_calibration_is_blind_and_deterministic(tmp_path: Path) -> None:
    rows = load_dataset(ROOT / "data/prompts.csv")
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    export_calibration(first, rows)
    export_calibration(second, list(reversed(rows)))
    assert first.read_bytes() == second.read_bytes()
    with first.open(newline="", encoding="utf-8") as stream:
        data = list(csv.DictReader(stream))
    assert Counter(row["phase"] for row in data) == {"calibration": 26, "double_review": 13}
    assert len({row["id"] for row in data}) == 39
    assert all("suggested_tier" not in row and not row["assigned_tier"] for row in data)
    with pytest.raises(FileExistsError):
        export_calibration(first, rows)


@pytest.mark.parametrize("edit", [
    {"review_status": "approved"},
    {"review_status": "approved", "reviewed_tier": "medium", "reviewer_id": "test"},
    {"review_status": "excluded", "reviewer_id": "test"},
    {"review_status": "needs_discussion", "reviewer_id": "test", "reviewed_tier": "simple"},
    {"review_status": "unreviewed", "reviewer_id": "test"},
])
def test_invalid_review_state(tmp_path: Path, rows: list[PromptRecord], edit: dict[str, str]) -> None:
    path = tmp_path / "review.csv"
    export_review(path, rows)
    _edit_review(path, {"A": edit})
    with pytest.raises(DatasetError, match="inconsistent review"):
        review_summary(path, rows)


def test_review_import_requires_complete_unchanged_snapshot(tmp_path: Path, rows: list[PromptRecord]) -> None:
    path = tmp_path / "review.csv"
    export_review(path, rows[:1])
    with pytest.raises(DatasetError, match="missing review rows"):
        review_summary(path, rows)
    with pytest.raises(DatasetError, match="stale"):
        review_summary(path, [replace(rows[0], prompt="Different request.")])
    path.write_text("", encoding="utf-8")
    with pytest.raises(DatasetError, match="unexpected review columns"):
        review_summary(path, rows)


def test_rebuild_preserves_reviews_and_approval_export_is_gated(
    tmp_path: Path, rows: list[PromptRecord], capsys: pytest.CaptureFixture[str],
) -> None:
    source, review, approved = (tmp_path / name for name in ("input.csv", "review.csv", "approved.csv"))
    write_dataset(source, rows)
    args = ["--input", str(source), "--review", str(review), "--seed", str(tmp_path / "seed.csv"),
            "--report", str(tmp_path / "report.json")]
    assert main(["build", *args]) == 0
    _edit_review(review, {"A": {"review_status": "approved", "reviewed_tier": "simple", "reviewer_id": "test"}})
    before = review.read_bytes()
    assert main(["build", *args]) == 0
    assert review.read_bytes() == before
    assert main(["export-approved", *args, "--output", str(approved)]) == 1
    assert not approved.exists()
    _edit_review(review, {
        "B": {"review_status": "approved", "reviewed_tier": "medium", "reviewer_id": "test"},
        "C": {"review_status": "approved", "reviewed_tier": "complex", "reviewer_id": "test"},
        "D": {"review_status": "excluded", "reviewer_id": "test", "review_notes": "Test exclusion"},
    })
    assert approved_records(review, rows) == rows[:3]
    capsys.readouterr()
    assert main(["export-approved", *args, "--output", str(approved)]) == 0
    assert load_dataset(approved) == rows[:3]
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["approved_sha256"] == fingerprint(rows[:3])
    assert manifest["dataset_version"].startswith("external-approved-")
    assert main(["export-approved", *args, "--output", str(approved)]) == 1
