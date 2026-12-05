import csv
import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from app.classifier.dataset import DatasetError, load_dataset
from app.classifier.dataset_annotation import (
    SHEET_COLUMNS, Assessment, load_assessments, plan_spot_checks, training_records,
)
from scripts.annotate_dataset import DATA, _prepare_sheet, main


@pytest.fixture(scope="module")
def assessments() -> list[Assessment]:
    return load_assessments(
        load_dataset(DATA / "prompts.csv"), DATA / "prompts_ai_blind.csv",
        DATA / "prompts_ai_pass_1.csv", DATA / "prompts_ai_pass_2.csv",
    )


def _completed(path: Path, rows: list[Assessment], reviewer: str, *, overrides=None) -> None:
    overrides = overrides or {}
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, SHEET_COLUMNS)
        writer.writeheader()
        for item in rows:
            decision, tier = overrides.get(item.blind_id, ("verify", item.provisional_tier or item.first.tier))
            writer.writerow({
                "review_key": item.blind_id, "prompt": item.record.prompt,
                "reviewer_id": reviewer, "decision": decision, "reviewed_tier": tier,
                "notes": "Fixture decision for policy verification",
            })


def test_plan_is_reproducible_and_covers_risk(assessments: list[Assessment]) -> None:
    representative, priority, sheets = plan_spot_checks(assessments)
    assert plan_spot_checks(list(reversed(assessments))) == (representative, priority, sheets)
    assert 30 <= len(representative) <= 50
    assert priority == {item.blind_id for item in assessments if item.requires_review}
    assert {item.blind_id for sheet in sheets for item in sheet} == representative | priority
    assert len({item.record.task for item in assessments if item.blind_id in representative}) == 13


def test_stale_blind_snapshot_rejected() -> None:
    rows = load_dataset(DATA / "prompts.csv")
    rows[0] = replace(rows[0], prompt=rows[0].prompt + " (stale)")
    with pytest.raises(DatasetError, match="snapshot"):
        load_assessments(rows, DATA / "prompts_ai_blind.csv",
                         DATA / "prompts_ai_pass_1.csv", DATA / "prompts_ai_pass_2.csv")


def test_incomplete_ai_pass_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "partial.csv"
    bad.write_text("blind_id,tier,rationale,certainty,ambiguous,missing_context\n", encoding="utf-8")
    with pytest.raises(DatasetError, match="annotation is incomplete"):
        load_assessments(load_dataset(DATA / "prompts.csv"), DATA / "prompts_ai_blind.csv",
                         bad, DATA / "prompts_ai_pass_2.csv")


def test_blank_review_blocks_export_and_prepare_preserves_annotations(
    tmp_path: Path, assessments: list[Assessment],
) -> None:
    _, _, (first, second) = plan_spot_checks(assessments)
    paths = tmp_path / "first.csv", tmp_path / "second.csv"
    _prepare_sheet(paths[0], first)
    _prepare_sheet(paths[1], second)
    assert paths[0].read_text(encoding="utf-8").splitlines()[0] == ",".join(SHEET_COLUMNS)
    _completed(paths[0], first, "member-a")
    before = paths[0].read_bytes()
    _prepare_sheet(paths[0], first)
    assert paths[0].read_bytes() == before
    with pytest.raises(DatasetError, match="incomplete"):
        training_records(assessments, paths, {})


def test_human_disagreement_and_stale_prompt_block_export(
    tmp_path: Path, assessments: list[Assessment],
) -> None:
    _, _, (first, second) = plan_spot_checks(assessments)
    paths = tmp_path / "first.csv", tmp_path / "second.csv"
    shared = first[0]
    _completed(paths[0], first, "member-a")
    _completed(paths[1], second, "member-b", overrides={shared.blind_id: ("exclude", "")})
    with pytest.raises(DatasetError, match="still disagree"):
        training_records(assessments, paths, {})
    stale = [replace(first[0], record=replace(first[0].record, prompt="Different content.")), *first[1:]]
    _completed(paths[0], stale, "member-a")
    with pytest.raises(DatasetError, match="stale"):
        training_records(assessments, paths, {})


def test_export_uses_human_tiers_and_preserves_ai_provenance(
    tmp_path: Path, assessments: list[Assessment],
) -> None:
    _, priority, (first, second) = plan_spot_checks(assessments)
    paths = tmp_path / "first.csv", tmp_path / "second.csv"
    disputed = next(a for a in first if not a.provisional_tier)
    _completed(paths[0], first, "member-a", overrides={disputed.blind_id: ("exclude", "")})
    _completed(paths[1], second, "member-b", overrides={disputed.blind_id: ("exclude", "")})
    approved, provenance, excluded = training_records(assessments, paths, {})
    assert len(approved) == len(assessments) - 1
    assert excluded == {disputed.record.id: "human_excluded"}
    assert set(provenance.values()) == {"human_verified", "ai_reviewed_only"}
    assert all(provenance[a.record.id] == "human_verified"
               for a in assessments if a.blind_id in priority and a.record.id not in excluded)
    assert all(provenance[a.record.id] == "ai_reviewed_only" for a in assessments
               if a not in first and a not in second)
    checked = next(a for a in first if a.provisional_tier)
    alternative = "complex" if checked.provisional_tier != "complex" else "simple"
    with pytest.raises(DatasetError, match="Inconsistent strict"):
        training_records(assessments, paths, {checked.record.id: ("approved", alternative)})


def test_cli_requires_explicit_authorization(tmp_path: Path) -> None:
    output = tmp_path / "output.csv"
    with pytest.raises(SystemExit) as error:
        main(["export-ai-assisted", "--output", str(output)])
    assert error.value.code == 2
    assert not output.exists()


def test_cli_exports_completed_fixture_with_hashed_provenance(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], assessments: list[Assessment],
) -> None:
    _, _, (first, second) = plan_spot_checks(assessments)
    first_path, second_path, output = (tmp_path / name for name in ("one.csv", "two.csv", "output.csv"))
    _completed(first_path, first, "fixture-a")
    _completed(second_path, second, "fixture-b")
    assert main(["export-ai-assisted", "--member-1", str(first_path), "--member-2", str(second_path),
                 "--authorize-ai-assisted", "--output", str(output)]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["export_csv_sha256"] == sha256(output.read_bytes()).hexdigest()
    assert manifest["provenance_counts"] == {"ai_reviewed_only": 198, "human_verified": 75}
    assert len(load_dataset(output)) == 273
