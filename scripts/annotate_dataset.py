"""Prepare M04-V3 reports or explicitly authorize a completed AI-assisted export."""

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, replace
from pathlib import Path

from app.classifier.dataset import (
    COLUMNS, DatasetError, PromptRecord, load_dataset, load_review, summarize_dataset, validate_dataset,
)
from app.classifier.dataset_annotation import (
    SHEET_COLUMNS, Assessment, load_assessments, plan_spot_checks, read_spot_sheet, training_records,
)
from app.classifier.dataset_quality import RUBRIC_VERSION, diagnostics, fingerprint, validate_families

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
REPORT = ROOT / "reports" / "dataset_quality_v3.json"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _prepare_sheet(path: Path, assigned: Sequence[Assessment]) -> None:
    if path.exists():
        read_spot_sheet(path, assigned, completed=False)
        return
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=SHEET_COLUMNS)
        writer.writeheader()
        writer.writerows({"review_key": a.blind_id, "prompt": a.record.prompt} for a in assigned)


def _stats(records: Sequence[PromptRecord]) -> dict[str, object]:
    validation = validate_dataset(records)
    return {"summary": summarize_dataset(records, validation), "diagnostics": diagnostics(records, validation)}


def build_annotation_report(
    items: Sequence[Assessment],
    editorial: dict[str, dict[str, str]],
    family_metadata: dict[str, dict],
    sheets: tuple[Path, Path],
    strict_review: dict[str, tuple[str, str]],
) -> dict[str, object]:
    representative, priority, assignments = plan_spot_checks(items)
    left, right = (read_spot_sheet(path, rows, completed=False)
                   for path, rows in zip(sheets, assignments, strict=True))
    reconciled = left | right
    for key in left.keys() & right.keys():
        a, b = left[key], right[key]
        if a.reviewer_id == b.reviewer_id or (a.decision, a.tier) != (b.decision, b.tier):
            reconciled.pop(key)
    human_verified = {a.record.id: reconciled[a.blind_id].tier for a in items
                      if a.blind_id in reconciled and reconciled[a.blind_id].decision == "verify"}
    human_excluded = {a.record.id for a in items
                      if a.blind_id in reconciled and reconciled[a.blind_id].decision == "exclude"}
    conflicts = human_verified.keys() & human_excluded
    for identifier, (status, tier) in strict_review.items():
        if status in {"approved", "changed"}:
            if identifier in human_excluded or human_verified.get(identifier, tier) != tier:
                conflicts.add(identifier)
            human_verified[identifier] = tier
        elif status == "excluded":
            if identifier in human_verified:
                conflicts.add(identifier)
            human_excluded.add(identifier)
    for identifier in conflicts:
        human_verified.pop(identifier, None)
    human_excluded -= conflicts
    by_id = sorted(items, key=lambda a: a.record.id)
    original = [a.record for a in by_id]
    provisional = [replace(a.record, tier=a.provisional_tier) for a in by_id if a.provisional_tier]
    original_at_matched_coverage = [a.record for a in by_id if a.provisional_tier]
    paired = [a for a in by_id if a.first.tier and a.second.tier]
    agreement = sum(a.first.tier == a.second.tier for a in paired)
    return {
        "version": "m04-v3-ai-annotation",
        "rubric_version": RUBRIC_VERSION,
        "candidate_sha256": fingerprint(original),
        "method": {
            "first": "AI reassessed shuffled prompt-only records; the annotator had historical V2 context.",
            "second": "New AI context saw only the rubric, opaque keys and shuffled text.",
            "certainty": "Subjective qualitative judgment, not a calibrated probability.",
            "provisional": "Use matching tiers for descriptive diagnostics. Different tiers stay unresolved until human review.",
            "limitations": "AI passes may have correlated errors. All candidate text is synthetic. No benchmark was used.",
        },
        "counts": {
            "total": len(items), "ai_reviewed": len(items), "paired_tiers": len(paired),
            "ai_agreed": agreement, "ai_disagreed": len(paired) - agreement,
            "ai_agreement_fraction": agreement / len(paired) if paired else None,
            "ai_abstentions": len(items) - len(paired),
            "ambiguous": sum(a.first.ambiguous or a.second.ambiguous for a in items),
            "recommended_human_review": len(representative | priority),
            "proposed_exclusions": sum(entry["recommendation"] == "exclude" for entry in editorial.values()),
            "provisional_changed": sum(a.provisional_tier != a.record.tier for a in by_id if a.provisional_tier),
            "provisional_unchanged": sum(a.provisional_tier == a.record.tier for a in by_id),
            "unresolved": sum(not a.provisional_tier for a in by_id),
            "human_verified": len(human_verified),
            "human_excluded": len(human_excluded),
            "human_status_conflicts": len(conflicts),
        },
        "spot_check": {
            "representative": len(representative), "priority": len(priority),
            "unique": len(representative | priority), "member_1": len(left), "member_2": len(right),
            "shared": len(left.keys() & right.keys()),
        },
        "original_suggested": _stats(original),
        "original_matched_coverage": _stats(original_at_matched_coverage),
        "provisional": _stats(provisional),
        "template_groups": {
            name: {a.record.id: a.provisional_tier for a in by_id if a.record.id in family["members"]}
            for name, family in family_metadata.items()
        },
        "annotations": [{
            "id": a.record.id, "blind_id": a.blind_id,
            "prompt_sha256": hashlib.sha256(a.record.prompt.encode("utf-8")).hexdigest(),
            "synthetic_suggested_tier": a.record.tier, "ai_pass_1": asdict(a.first), "ai_pass_2": asdict(a.second),
            "provisional_tier": a.provisional_tier or None,
            "human_verified_tier": human_verified.get(a.record.id),
            "label_status": ("human_verified" if a.record.id in human_verified
                             else "human_excluded" if a.record.id in human_excluded
                             else "unresolved" if not a.provisional_tier or a.record.id in conflicts else "ai_reviewed"),
            "human_verification_recommended": a.blind_id in representative | priority,
            "priority_review": a.requires_review,
            "editorial_recommendation": editorial.get(a.record.id),
        } for a in by_id],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "export-ai-assisted"))
    parser.add_argument("--member-1", type=Path, default=DATA / "prompts_spot_check_member_1.csv")
    parser.add_argument("--member-2", type=Path, default=DATA / "prompts_spot_check_member_2.csv")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--authorize-ai-assisted", action="store_true",
                        help="Explicitly authorize a training snapshot containing AI-only labels")
    args = parser.parse_args(argv)
    if args.action == "export-ai-assisted" and (not args.authorize_ai_assisted or args.output is None):
        parser.error("AI-assisted export requires --authorize-ai-assisted and a new --output path")
    try:
        candidates = load_dataset(DATA / "prompts.csv")
        if validate_dataset(candidates).errors:
            raise DatasetError("Candidate snapshot is invalid")
        strict_review = load_review(DATA / "prompts_review.csv", candidates)
        families = validate_families(DATA / "template_families.json", candidates)
        inputs = tuple(DATA / name for name in ("prompts_ai_blind.csv", "prompts_ai_pass_1.csv", "prompts_ai_pass_2.csv"))
        items = load_assessments(candidates, *inputs)
        sheets = (args.member_1, args.member_2)
        paths = [*inputs, *sheets, REPORT, DATA / "prompts.csv", DATA / "prompts_review.csv",
                 DATA / "template_families.json", DATA / "prompts_ai_adjudication.json"]
        if args.output is not None:
            paths.append(args.output)
        if len({path.resolve() for path in paths}) != len(paths):
            raise DatasetError("Inputs, reports and outputs must use distinct paths")
        if args.action == "prepare":
            _, _, assignments = plan_spot_checks(items)
            for path, assigned in zip(sheets, assignments, strict=True):
                _prepare_sheet(path, assigned)
            editorial = json.loads((DATA / "prompts_ai_adjudication.json").read_text(encoding="utf-8"))
            report = build_annotation_report(items, editorial, families, sheets, strict_review)
            report["annotation_inputs_sha256"] = {path.name: _sha(path) for path in inputs}
            REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(json.dumps({"counts": report["counts"], "spot_check": report["spot_check"]}, indent=2))
            return 0
        approved, provenance, excluded = training_records(items, sheets, strict_review)
        tiers = {row.id: row.tier for row in approved}
        for name, family in families.items():
            members = family["members"]
            family_tiers = {tiers[i] for i in members if i in tiers}
            if ((family["type"] == "Type A" and len(family_tiers) > 1)
                    or (family["type"] == "Type B" and all(i in tiers for i in members) and len(family_tiers) < 2)):
                raise DatasetError(f"Human decisions conflict with the documented contrast in {name}")
        snapshot_hash = fingerprint(approved)
        manifest = {
            "version": f"m04-v3-ai-assisted-{snapshot_hash[:12]}", "rubric_version": RUBRIC_VERSION,
            "candidate_sha256": fingerprint(candidates), "ordered_records_sha256": snapshot_hash,
            "authorization": "explicit_ai_assisted_export_flag",
            "included": len(approved), "excluded": excluded,
            "provenance_counts": dict(Counter(provenance.values())),
            "input_sha256": {path.name: _sha(path) for path in (*inputs, DATA / "prompts_review.csv")},
            "member_1_sheet_sha256": _sha(sheets[0]), "member_2_sheet_sha256": _sha(sheets[1]),
        }
        with args.output.open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, (*COLUMNS, "label_provenance"))
            writer.writeheader()
            writer.writerows({**asdict(row), "label_provenance": provenance[row.id]} for row in approved)
        manifest["export_csv_sha256"] = _sha(args.output)
        print(json.dumps(manifest, indent=2, sort_keys=True))
        return 0
    except (OSError, DatasetError, json.JSONDecodeError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
