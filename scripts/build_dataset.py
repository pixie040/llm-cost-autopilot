"""Regenerate deterministic M04 artifacts from the authored candidate CSV."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from app.classifier.dataset import (
    DatasetError,
    approved_records,
    assert_evaluation_separation,
    export_review,
    load_dataset,
    review_summary,
    summarize_dataset,
    validate_dataset,
    write_dataset,
)
from app.classifier.dataset_quality import (
    DATASET_VERSION,
    RUBRIC_VERSION,
    diagnostics,
    export_calibration,
    fingerprint,
    validate_families,
)

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "validate", "calibration", "export-approved"),
                        nargs="?", default="build")
    parser.add_argument("--input", type=Path, default=ROOT / "data" / "prompts.csv")
    parser.add_argument("--evaluation", type=Path, help="Optional independent evaluation CSV")
    parser.add_argument("--review", type=Path, default=ROOT / "data" / "prompts_review.csv")
    parser.add_argument("--seed", type=Path, default=ROOT / "data" / "prompts_seed.csv")
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "dataset_quality.json")
    parser.add_argument("--families", type=Path, help="Optional multi-record family metadata JSON")
    parser.add_argument("--output", type=Path, help="New CSV for calibration or approved records")
    args = parser.parse_args(argv)

    try:
        canonical = args.input.resolve() == ROOT / "data" / "prompts.csv"
        archived = args.input.resolve() == ROOT / "data" / "baseline" / "prompts.csv"
        families_path = args.families or (ROOT / "data" / "template_families.json" if canonical else None)
        paths = [args.input, args.review, args.seed, args.report]
        paths.extend(path for path in (args.evaluation, args.output, families_path) if path is not None)
        if len({path.resolve() for path in paths}) != len(paths):
            raise DatasetError("Input, evaluation, review, seed and report paths must be distinct")
        if archived and args.action == "build":
            raise DatasetError("Archived baseline is read-only; use validate with its archived --review")
        records = load_dataset(args.input)
        result = validate_dataset(records)
        report = summarize_dataset(records, result)
        report["manifest"] = {
            "dataset_version": DATASET_VERSION if canonical else "m04-v1" if archived else "external",
            "rubric_version": RUBRIC_VERSION if not archived else "1.0",
            "ordered_records_sha256": fingerprint(records),
        }
        report["diagnostics"] = diagnostics(records, result)
        if families_path is not None and not result.errors:
            report["template_families"] = validate_families(families_path, records)
        if canonical:
            original = load_dataset(ROOT / "data" / "baseline" / "prompts.csv")
            original_result = validate_dataset(original)
            baseline = summarize_dataset(original, original_result)
            baseline["manifest"] = {"dataset_version": "m04-v1", "rubric_version": "1.0",
                                    "ordered_records_sha256": fingerprint(original)}
            baseline["diagnostics"] = diagnostics(original, original_result)
            baseline["review"] = review_summary(ROOT / "data" / "baseline" / "prompts_review.csv", original)
            report["baseline_comparison"] = baseline
        if args.evaluation is not None:
            evaluation = load_dataset(args.evaluation)
            if validate_dataset(evaluation).errors:
                raise DatasetError("Independent evaluation CSV contains invalid records")
            assert_evaluation_separation(records, evaluation)
        report["evaluation_overlap_check"] = "passed" if args.evaluation else "no_evaluation_supplied"
        if args.action in {"calibration", "export-approved"}:
            if args.output is None or result.errors:
                raise DatasetError("A new --output path and valid candidates are required")
            if args.action == "calibration":
                export_calibration(args.output, records)
            else:
                approved = approved_records(args.review, records)
                approved_hash = fingerprint(approved)
                manifest = {
                    "dataset_version": f"{report['manifest']['dataset_version']}-approved-{approved_hash[:12]}",
                    "candidate_sha256": fingerprint(records),
                    "approved_sha256": approved_hash,
                    "review_sha256": hashlib.sha256(args.review.read_bytes()).hexdigest(),
                    "approved_records": len(approved),
                }
                write_dataset(args.output, approved, exclusive=True)
                print(json.dumps(manifest, indent=2))
            return 0
        if args.action == "build" and not result.errors:
            if not args.review.exists():
                args.review.parent.mkdir(parents=True, exist_ok=True)
                export_review(args.review, records)
        report["review"] = review_summary(args.review, records) if args.review.exists() and not result.errors else None
        report["leakage_risks"] = [
            "Synthetic writing patterns may make randomly split examples easier.",
            "Group related templates and source families before splitting. Review near matches manually.",
            "Use an independently authored benchmark outside classifier development.",
        ]
        report["limitations"] = [
            "Synthetic suggestions are subjective and do not measure whether either model answers correctly.",
            "Length-bin and keyword diagnostics are descriptive, calculated on the full candidate corpus.",
            "Token overlap misses semantic paraphrases. An overlap check alone cannot establish independence.",
        ]
        if args.action == "build":
            if not result.errors:
                args.seed.parent.mkdir(parents=True, exist_ok=True)
                write_dataset(args.seed, records[:15])
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except (DatasetError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(bool(result.errors))


if __name__ == "__main__":
    raise SystemExit(main())
