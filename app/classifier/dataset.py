"""Offline prompt dataset contracts, diagnostics and exports."""

import csv
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from itertools import combinations
from pathlib import Path
from statistics import mean, median

from pydantic import ValidationError

from app.schemas import ComplexityTier, PromptRequest


@dataclass(frozen=True)
class PromptRecord:
    id: str
    prompt: str
    task: str
    tier: str
    source: str
    template_group: str


COLUMNS = tuple(PromptRecord.__dataclass_fields__)
TASKS = (
    "factual_qa", "definition", "math", "logic", "programming", "debugging",
    "summarization", "transformation", "comparison", "data_analysis",
    "system_design", "structured_output", "problem_solving",
)
REVIEW_COLUMNS = ("suggested_tier", "reviewed_tier", "review_status", "reviewer_id", "review_notes")
TIERS = tuple(ComplexityTier)


class DatasetError(ValueError):
    """A dataset cannot be parsed or a requested operation is unsafe."""


@dataclass(frozen=True)
class Issue:
    code: str
    rows: tuple[int, ...]
    detail: str


@dataclass(frozen=True)
class DatasetValidation:
    errors: tuple[Issue, ...]
    warnings: tuple[Issue, ...]


def load_dataset(path: Path) -> list[PromptRecord]:
    """Parse a UTF-8 CSV with optional BOM. Validate field values separately."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            header = next(reader, [])
            missing = set(COLUMNS) - set(header)
            if missing or len(header) != len(set(header)):
                raise DatasetError(f"{path}: missing columns {sorted(missing)} or duplicate headers")
            records = []
            for row in reader:
                if len(row) != len(header):
                    raise DatasetError(f"{path}: wrong column count at line {reader.line_num}")
                values = dict(zip(header, row))
                records.append(PromptRecord(**{name: values[name] for name in COLUMNS}))
            return records
    except (OSError, UnicodeError, csv.Error) as error:
        raise DatasetError(f"{path}: {error}") from error


def normalize_prompt(prompt: str) -> str:
    """Fold Unicode compatibility forms, case and whitespace for diagnostics."""
    return " ".join(unicodedata.normalize("NFKC", prompt).casefold().split())


def _prompt_groups(records: Sequence[PromptRecord]) -> dict[str, list[int]]:
    groups: dict[str, list[int]] = defaultdict(list)
    for index, record in enumerate(records, 1):
        key = normalize_prompt(record.prompt)
        if key:
            groups[key].append(index)
    return groups


def validate_dataset(
    records: Sequence[PromptRecord], *, similarity_threshold: float = 0.82,
) -> DatasetValidation:
    """Check values and return issue locations as one-based data row numbers."""
    if not 0 < similarity_threshold <= 1:
        raise ValueError("similarity_threshold must be in (0, 1]")
    errors: list[Issue] = []
    warnings: list[Issue] = []
    if not records:
        errors.append(Issue("empty_dataset", (), "At least one record is required"))
    ids: dict[str, list[int]] = defaultdict(list)
    for index, record in enumerate(records, 1):
        for field, value in asdict(record).items():
            if not value.strip():
                errors.append(Issue("missing_value", (index,), field))
        if record.id.strip():
            ids[record.id.strip()].append(index)
        try:
            PromptRequest(prompt=record.prompt)
        except ValidationError as error:
            errors.append(Issue("invalid_prompt", (index,), error.errors()[0]["msg"]))
        if record.tier not in TIERS:
            errors.append(Issue("invalid_tier", (index,), record.tier))
        if record.task not in TASKS:
            errors.append(Issue("invalid_task", (index,), record.task))
    for identifier, rows in ids.items():
        if len(rows) > 1:
            errors.append(Issue("duplicate_id", tuple(rows), identifier))
    groups = _prompt_groups(records)
    for rows in groups.values():
        if len(rows) < 2:
            continue
        prompts = {records[row - 1].prompt for row in rows}
        code = "exact_duplicate" if len(prompts) == 1 else "normalized_duplicate"
        warnings.append(Issue(code, tuple(rows), "Repeated prompt"))
        tiers = {records[row - 1].tier for row in rows}
        if len(tiers) > 1:
            errors.append(Issue("conflicting_labels", tuple(rows), ", ".join(sorted(tiers))))
    word_sets = [(rows[0], set(re.findall(r"\b\w+\b", key))) for key, rows in groups.items()]
    for (left, left_words), (right, right_words) in combinations(word_sets, 2):
        if min(len(left_words), len(right_words)) < 4:
            continue
        score = len(left_words & right_words) / len(left_words | right_words)
        if score >= similarity_threshold:
            warnings.append(Issue("similar_prompt", (left, right), f"Token overlap {score:.3f}"))
    return DatasetValidation(tuple(errors), tuple(warnings))


def deduplicate(records: Sequence[PromptRecord]) -> list[PromptRecord]:
    """Keep the first normalized match after rejecting conflicting tiers."""
    kept: list[PromptRecord] = []
    tiers: dict[str, str] = {}
    for record in records:
        key = normalize_prompt(record.prompt)
        if key and key in tiers:
            if tiers[key] != record.tier:
                raise DatasetError(f"Conflicting labels for repeated prompt at {record.id}")
            continue
        if key:
            tiers[key] = record.tier
        kept.append(record)
    return kept


def write_dataset(path: Path, records: Sequence[PromptRecord], *, exclusive: bool = False) -> None:
    with path.open("x" if exclusive else "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, COLUMNS)
        writer.writeheader()
        writer.writerows(asdict(record) for record in records)


def export_review(path: Path, records: Sequence[PromptRecord]) -> None:
    """Create a blank review sheet. Existing human edits are protected."""
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, (*COLUMNS, *REVIEW_COLUMNS))
        writer.writeheader()
        for record in records:
            writer.writerow({
                **asdict(record), "suggested_tier": record.tier, "review_status": "unreviewed",
            })


def review_summary(path: Path, records: Sequence[PromptRecord]) -> dict[str, dict[str, int]]:
    """Check review rows against candidates and count status and effective tiers."""
    decisions = load_review(path, records)
    statuses = Counter(status for status, _ in decisions.values())
    tiers: Counter[str] = Counter()
    for record in records:
        status, reviewed = decisions[record.id]
        if status != "excluded":
            tiers[reviewed or record.tier] += 1
    return {"status_counts": dict(statuses), "effective_tier_counts": dict(tiers)}


def load_review(path: Path, records: Sequence[PromptRecord]) -> dict[str, tuple[str, str]]:
    """Import decisions keyed by ID after checking each original candidate field."""
    expected = {record.id: record for record in records}
    decisions: dict[str, tuple[str, str]] = {}
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if reader.fieldnames != [*COLUMNS, *REVIEW_COLUMNS]:
                raise DatasetError(f"{path}: unexpected review columns")
            for row in reader:
                if None in row or None in row.values():
                    raise DatasetError(f"{path}: malformed review row at line {reader.line_num}")
                identifier = row["id"]
                record = expected.pop(identifier, None)
                if record is None or any(row[key] != value for key, value in asdict(record).items()):
                    raise DatasetError(f"{path}: stale, unknown or repeated review row {identifier}")
                status = row["review_status"]
                reviewed = row["reviewed_tier"]
                reviewer = row["reviewer_id"].strip()
                if row["suggested_tier"] != record.tier:
                    raise DatasetError(f"{path}: suggested tier changed for {identifier}")
                match status:
                    case "unreviewed":
                        valid = not reviewed and not reviewer
                    case "needs_discussion" | "excluded":
                        valid = not reviewed and bool(reviewer and row["review_notes"].strip())
                    case "approved":
                        valid = reviewed == record.tier and bool(reviewer)
                    case "changed":
                        valid = reviewed in TIERS and reviewed != record.tier and bool(
                            reviewer and row["review_notes"].strip()
                        )
                    case _:
                        valid = False
                if not valid:
                    raise DatasetError(f"{path}: inconsistent review fields for {identifier}")
                decisions[identifier] = (status, reviewed)
    except (OSError, UnicodeError, csv.Error) as error:
        raise DatasetError(f"{path}: {error}") from error
    if expected:
        raise DatasetError(f"{path}: missing review rows for {', '.join(expected)}")
    return decisions


def approved_records(path: Path, records: Sequence[PromptRecord]) -> list[PromptRecord]:
    """Require final dispositions for every row and return human-approved records."""
    decisions = load_review(path, records)
    pending = [identifier for identifier, (status, _) in decisions.items()
               if status in {"unreviewed", "needs_discussion"}]
    if pending:
        raise DatasetError(f"Approval pending for {len(pending)} records")
    approved = [
        replace(record, tier=decisions[record.id][1])
        for record in records if decisions[record.id][0] in {"approved", "changed"}
    ]
    if validate_dataset(approved).errors or len(deduplicate(approved)) != len(approved):
        raise DatasetError("Approved dataset is empty, invalid or contains repeated prompts")
    if set(row.tier for row in approved) != set(TIERS):
        raise DatasetError("Approved dataset must cover all three tiers")
    return approved


def assert_evaluation_separation(
    candidates: Sequence[PromptRecord], evaluation: Sequence[PromptRecord],
) -> None:
    """Reject shared IDs, normalized prompts or template groups."""
    candidate_keys = (
        {r.id.strip() for r in candidates}, set(_prompt_groups(candidates)),
        {r.template_group.strip() for r in candidates},
    )
    evaluation_keys = (
        {r.id.strip() for r in evaluation}, set(_prompt_groups(evaluation)),
        {r.template_group.strip() for r in evaluation},
    )
    for label, left, right in zip(("ID", "prompt", "template group"), candidate_keys, evaluation_keys):
        if left & right:
            raise DatasetError(f"Evaluation overlap in {label}")


def _length_statistics(lengths: Sequence[int]) -> dict[str, float | int | None]:
    if not lengths:
        return dict.fromkeys(("min", "max", "mean", "median"))
    return {"min": min(lengths), "max": max(lengths), "mean": mean(lengths), "median": median(lengths)}


def summarize_dataset(
    records: Sequence[PromptRecord], validation: DatasetValidation,
) -> dict[str, object]:
    """Compute candidate statistics and simple in-sample shortcut diagnostics."""
    counts = Counter(row.tier for row in records)
    task_tiers = Counter((row.task, row.tier) for row in records)
    length_bins: dict[str, Counter[str]] = defaultdict(Counter)
    keywords: dict[str, Counter[str]] = defaultdict(Counter)
    for row in records:
        size = len(row.prompt)
        length_bins["1-79" if size < 80 else "80-159" if size < 160 else "160+"][row.tier] += 1
        for word in set(re.findall(r"\b[a-z]{3,}\b", row.prompt.lower())):
            keywords[word][row.tier] += 1
    duplicate_groups = [rows for rows in _prompt_groups(records).values() if len(rows) > 1]
    keyword_examples = sorted(
        ((word, dict(sorted(tiers.items()))) for word, tiers in keywords.items()
         if sum(tiers.values()) >= 5 and max(tiers.values()) / sum(tiers.values()) >= 0.8),
        key=lambda entry: (-sum(entry[1].values()), entry[0]),
    )
    return {
        "total_records": len(records),
        "tier_counts": dict(counts),
        "task_counts": dict(Counter(row.task for row in records)),
        "task_by_tier": {task: {tier: task_tiers[task, tier] for tier in TIERS} for task in TASKS},
        "prompt_length_characters": _length_statistics([len(row.prompt) for row in records]),
        "prompt_length_by_tier": {
            tier: _length_statistics([len(row.prompt) for row in records if row.tier == tier])
            for tier in TIERS
        },
        "missing_values": sum(issue.code == "missing_value" for issue in validation.errors),
        "invalid_records": len({row for issue in validation.errors for row in issue.rows}),
        "duplicate_prompts": sum(len(rows) - 1 for rows in duplicate_groups),
        "duplicate_groups": len(duplicate_groups),
        "exact_duplicate_prompts": len(records) - len({row.prompt for row in records}),
        "conflicting_labels": sum(issue.code == "conflicting_labels" for issue in validation.errors),
        "unique_template_groups": len({row.template_group for row in records if row.template_group.strip()}),
        "source_counts": dict(Counter(row.source for row in records)),
        "length_bin_tier_counts": dict(length_bins),
        "length_bin_majority_fraction": (
            sum(max(tiers.values()) for tiers in length_bins.values()) / len(records) if records else None
        ),
        "overall_majority_fraction": max(counts.values()) / len(records) if records else None,
        "keywords_min_five_prompts_at_least_80_percent_one_tier": dict(keyword_examples),
        "errors": [asdict(issue) for issue in validation.errors],
        "warnings": [asdict(issue) for issue in validation.warnings],
    }
