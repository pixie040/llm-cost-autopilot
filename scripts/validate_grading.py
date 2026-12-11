"""Validate a blinded CSV and summarize the proposed pilot rubric."""
import argparse
import csv
import json
import re
from pathlib import Path

SCORES = ("correctness", "completeness", "instruction_following")
ESSENTIAL = "essential_requirements_met"
REQUIRED = {"answer_id", "prompt_id", "prompt", "response", *SCORES, "critical_error", "notes"}


def validate(path: Path) -> list[dict]:
    answers = []
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        fields = reader.fieldnames or []
        if len(fields) != len(set(fields)) or not REQUIRED <= set(fields) or set(fields) - REQUIRED - {ESSENTIAL}:
            raise ValueError("Expected blinded grading columns with optional essential_requirements_met")
        for index, row in enumerate(reader, 2):
            if None in row or None in row.values() or any(
                not row[field].strip() for field in ("answer_id", "prompt_id", "prompt")
            ):
                raise ValueError(f"Malformed grading record {index}")
            answer_id = row["answer_id"].strip()
            if answer_id in seen:
                raise ValueError(f"Duplicate answer ID at record {index}")
            seen.add(answer_id)
            scores = {}
            for field in SCORES:
                value = row[field].strip()
                if value and not re.fullmatch(r"[012](?:\.0+)?", value):
                    raise ValueError(f"Invalid {field} at record {index}")
                scores[field] = int(value[0]) if value else None
            flags = {}
            for field in ("critical_error", ESSENTIAL):
                value = row.get(field, "").strip().lower()
                if value not in {"", "yes", "no"}:
                    raise ValueError(f"Invalid {field} at record {index}")
                flags[field] = value or None
            total = sum(scores.values()) if None not in scores.values() else None
            if (flags["critical_error"] == "yes" or flags[ESSENTIAL] == "no"
                    or scores["correctness"] in (0, 1) or (total is not None and total < 5)):
                outcome = "FAIL"
            elif total is None or None in flags.values() or not row["notes"].strip():
                outcome = "UNVERIFIED"
            else:
                outcome = "PASS"
            answers.append(dict(answer_id=answer_id, prompt_id=row["prompt_id"], **scores, **flags,
                                total=total, outcome=outcome))
    if not answers:
        raise ValueError("Empty grading sheet")
    return answers


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(validate(args.input), indent=2))
    except (ValueError, OSError, csv.Error) as error:
        parser.exit(1, f"Grading validation failed: {error}\n")


if __name__ == "__main__":
    main()
