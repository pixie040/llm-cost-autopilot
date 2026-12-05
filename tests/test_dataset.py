import csv
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from app.classifier.dataset import (
    COLUMNS,
    REVIEW_COLUMNS,
    DatasetError,
    PromptRecord,
    assert_evaluation_separation,
    deduplicate,
    export_review,
    load_dataset,
    review_summary,
    summarize_dataset,
    validate_dataset,
    write_dataset,
)
from app.schemas.request import MAX_PROMPT_LENGTH
from scripts.build_dataset import ROOT, main


@pytest.fixture
def sample() -> PromptRecord:
    return PromptRecord("P001", "What is the capital of Finland?", "factual_qa", "simple", "synthetic", "capitals")


def test_load_valid_csv(tmp_path: Path, sample: PromptRecord) -> None:
    path = tmp_path / "candidate.csv"
    record = replace(sample, prompt='Repeat "hello",\nthen stop.')
    write_dataset(path, [record])
    assert load_dataset(path) == [record]
    assert not validate_dataset([record]).errors


@pytest.mark.parametrize("content, message", [
    ("id,prompt\na,b\n", "missing columns"),
    (",".join(COLUMNS) + '\nP001,"open\n', "unexpected end of data"),
    (",".join(COLUMNS) + "\nP001,short\n", "wrong column count"),
])
def test_invalid_csv(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "candidate.csv"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(DatasetError, match=message):
        load_dataset(path)


@pytest.mark.parametrize("field, value, code", [
    ("id", " ", "missing_value"),
    ("tier", "hard", "invalid_tier"),
    ("task", "unknown", "invalid_task"),
    ("prompt", " ", "invalid_prompt"),
    ("prompt", "x" * (MAX_PROMPT_LENGTH + 1), "invalid_prompt"),
    ("source", "", "missing_value"),
    ("template_group", " ", "missing_value"),
])
def test_invalid_record(sample: PromptRecord, field: str, value: str, code: str) -> None:
    issues = validate_dataset([replace(sample, **{field: value})]).errors
    assert any(issue.code == code and issue.rows == (1,) for issue in issues)


def test_duplicate_id(sample: PromptRecord) -> None:
    other = replace(sample, id=" P001 ", prompt="Name the capital of Italy.")
    assert validate_dataset([sample, other]).errors[0].code == "duplicate_id"


@pytest.mark.parametrize("prompt, code", [
    ("What is the capital of Finland?", "exact_duplicate"),
    (" WHAT  is the capital of FINLAND? ", "normalized_duplicate"),
])
def test_duplicate_prompt(sample: PromptRecord, prompt: str, code: str) -> None:
    other = replace(sample, id="P002", prompt=prompt)
    assert validate_dataset([sample, other]).warnings[0].code == code
    assert deduplicate([sample, other]) == [sample]


def test_duplicate_conflicting_labels(sample: PromptRecord) -> None:
    other = replace(sample, id="P002", tier="medium")
    assert validate_dataset([sample, other]).errors[0].code == "conflicting_labels"
    with pytest.raises(DatasetError, match="Conflicting labels"):
        deduplicate([sample, other])


def test_near_duplicate(sample: PromptRecord) -> None:
    first = replace(sample, prompt="Sort these example records by the first column in descending order")
    second = replace(first, id="P002", prompt=first.prompt.replace("descending", "ascending"))
    result = validate_dataset([first, second])
    assert not result.errors
    assert result.warnings[0].code == "similar_prompt"


def test_empty_dataset(tmp_path: Path) -> None:
    path = tmp_path / "candidate.csv"
    write_dataset(path, [])
    assert validate_dataset(load_dataset(path)).errors[0].code == "empty_dataset"


def test_summary(sample: PromptRecord) -> None:
    records = [
        replace(sample, prompt="Hi"),
        replace(sample, id="P002", prompt="Hello!", tier="medium", source=""),
    ]
    summary = summarize_dataset(records, validate_dataset(records))
    assert summary["total_records"] == 2
    assert summary["tier_counts"] == {"simple": 1, "medium": 1}
    assert summary["prompt_length_characters"] == {"min": 2, "max": 6, "mean": 4, "median": 4}
    assert summary["task_by_tier"]["factual_qa"] == {"simple": 1, "medium": 1, "complex": 0}
    assert summary["unique_template_groups"] == 1
    assert summary["invalid_records"] == summary["missing_values"] == 1


def test_review_export(tmp_path: Path, sample: PromptRecord) -> None:
    path = tmp_path / "review.csv"
    export_review(path, [sample])
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert list(rows[0]) == [*COLUMNS, *REVIEW_COLUMNS]
    assert rows[0]["suggested_tier"] == "simple"
    for field in ("reviewed_tier", "reviewer_id", "review_notes"):
        assert rows[0][field] == ""
    with pytest.raises(FileExistsError):
        export_review(path, [sample])
    assert review_summary(path, [sample])["status_counts"] == {"unreviewed": 1}
    rows[0].update(review_status="changed", reviewed_tier="medium", reviewer_id="test-reviewer", review_notes="fixture")
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, (*COLUMNS, *REVIEW_COLUMNS))
        writer.writeheader()
        writer.writerows(rows)
    assert review_summary(path, [sample])["effective_tier_counts"] == {"medium": 1}
    with pytest.raises(DatasetError, match="stale"):
        review_summary(path, [replace(sample, prompt="Edited candidate")])


@pytest.mark.parametrize("field, value, message", [
    ("id", "P001", "ID"),
    ("prompt", "  WHAT IS THE CAPITAL OF FINLAND? ", "prompt"),
    ("template_group", "capitals", "template group"),
])
def test_evaluation_overlap(sample: PromptRecord, field: str, value: str, message: str) -> None:
    evaluation = replace(sample, id="E001", prompt="Name one large ocean.", template_group="evaluation_ocean")
    assert_evaluation_separation([sample], [evaluation])
    with pytest.raises(DatasetError, match=message):
        assert_evaluation_separation([sample], [replace(evaluation, **{field: value})])


def test_reproducible_build_keeps_evaluation_separate(tmp_path: Path, sample: PromptRecord) -> None:
    evaluation_path = tmp_path / "independent.csv"
    evaluation = replace(sample, id="E001", prompt="Name one large ocean.", template_group="evaluation_ocean")
    write_dataset(evaluation_path, [evaluation])
    original_bytes = evaluation_path.read_bytes()
    args = ["build", "--evaluation", str(evaluation_path)]
    paths = {}
    for name, filename in (("seed", "seed.csv"), ("review", "review.csv"), ("report", "report.json")):
        paths[name] = tmp_path / filename
        args.extend((f"--{name}", str(paths[name])))
    assert main(args) == 0
    first = {name: path.read_bytes() for name, path in paths.items()}
    assert main(args) == 0
    assert {name: path.read_bytes() for name, path in paths.items()} == first
    assert evaluation_path.read_bytes() == original_bytes
    assert evaluation not in load_dataset(paths["review"])
    assert evaluation not in load_dataset(paths["seed"])
    report = json.loads(first["report"])
    assert report["evaluation_overlap_check"] == "passed"
    candidates = load_dataset(ROOT / "data" / "prompts.csv")
    assert report["total_records"] == len(candidates) == 273
    assert load_dataset(paths["seed"]) == candidates[:15]
    assert Counter(record.tier for record in candidates[:15]) == {"simple": 5, "medium": 5, "complex": 5}
