"""M04-V3 blind annotation, spot-check planning and reviewed export policy."""

import csv
import hashlib
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from app.classifier.dataset import TIERS, DatasetError, PromptRecord, deduplicate, validate_dataset

BLIND_COLUMNS = ("blind_id", "prompt")
PASS_COLUMNS = ("blind_id", "tier", "rationale", "certainty", "ambiguous", "missing_context")
SHEET_COLUMNS = ("review_key", "prompt", "reviewer_id", "decision", "reviewed_tier", "notes")


def _key(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def blind_records(records: Sequence[PromptRecord]) -> dict[str, PromptRecord]:
    """Assign opaque IDs in deterministic order without using the original tiers."""
    ordered = sorted(records, key=lambda row: _key("m04-v3-blind:" + row.id))
    return {f"B{index:03}": row for index, row in enumerate(ordered, 1)}


def read_checked_csv(path: Path, columns: tuple[str, ...]) -> list[dict[str, str]]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if reader.fieldnames != list(columns):
                raise DatasetError(f"{path}: unexpected columns")
            data = list(reader)
            if any(None in row or None in row.values() for row in data):
                raise DatasetError(f"{path}: malformed row")
            return data
    except (UnicodeError, csv.Error) as error:
        raise DatasetError(f"{path}: {error}") from error


@dataclass(frozen=True)
class AiJudgment:
    tier: str
    rationale: str
    certainty: str
    ambiguous: bool
    missing_context: str


@dataclass(frozen=True)
class Assessment:
    blind_id: str
    record: PromptRecord
    first: AiJudgment
    second: AiJudgment

    @property
    def provisional_tier(self) -> str:
        return self.first.tier if self.first.tier == self.second.tier else ""

    @property
    def requires_review(self) -> bool:
        return not self.provisional_tier or any(
            judgment.ambiguous or judgment.missing_context or judgment.certainty == "low"
            for judgment in (self.first, self.second)
        )


def _read_pass(path: Path, expected: set[str]) -> dict[str, AiJudgment]:
    judgments = {}
    for row in read_checked_csv(path, PASS_COLUMNS):
        key = row["blind_id"]
        tier, rationale, certainty, ambiguous, context = (row[column].strip() for column in PASS_COLUMNS[1:])
        if (key not in expected or key in judgments or (tier and tier not in TIERS)
                or not rationale or certainty not in {"high", "medium", "low"}
                or ambiguous not in {"true", "false"} or (not tier and ambiguous != "true")):
            raise DatasetError(f"{path}: invalid or duplicate AI judgment for {key}")
        judgments[key] = AiJudgment(tier, rationale, certainty, ambiguous == "true", context)
    if judgments.keys() != expected:
        raise DatasetError(f"{path}: AI annotation is incomplete")
    return judgments


def load_assessments(
    records: Sequence[PromptRecord], blind_path: Path, first_path: Path, second_path: Path,
) -> list[Assessment]:
    blind = blind_records(records)
    actual = read_checked_csv(blind_path, BLIND_COLUMNS)
    expected = [{"blind_id": key, "prompt": row.prompt} for key, row in blind.items()]
    if actual != expected:
        raise DatasetError("Blind prompts do not match the ordered candidate snapshot")
    first = _read_pass(first_path, set(blind))
    second = _read_pass(second_path, set(blind))
    return [Assessment(key, record, first[key], second[key]) for key, record in blind.items()]


def plan_spot_checks(
    assessments: Sequence[Assessment],
) -> tuple[set[str], set[str], tuple[list[Assessment], list[Assessment]]]:
    """Cover task/tier pairs, length extremes and contrasts, then add every risky row."""
    ordered = sorted(assessments, key=lambda a: _key("spot-check:" + a.blind_id))
    agreed = [a for a in ordered if a.provisional_tier and not a.requires_review]
    representative = {
        a.blind_id for a in assessments if a.record.template_group.startswith(("contrast_a_", "contrast_b_"))
    }
    extremes = []
    for tier in TIERS:
        pool = [a for a in agreed if a.provisional_tier == tier]
        if pool:
            extremes.extend((min(pool, key=lambda a: len(a.record.prompt)),
                             max(pool, key=lambda a: len(a.record.prompt))))
    representative.update(a.blind_id for a in extremes)
    pairs = {(a.record.task, a.provisional_tier) for a in ordered if a.blind_id in representative}
    for a in [*agreed, *ordered]:
        pair = (a.record.task, a.provisional_tier or a.record.tier)
        if pair not in pairs:
            representative.add(a.blind_id)
            pairs.add(pair)
    for word in ("design", "prove", "name", "explain", "compare", "implement"):
        match = next((a for a in agreed if a.blind_id not in representative
                      and re.search(rf"\b{word}\b", a.record.prompt, re.I)), None)
        if match is not None and len(representative) < 48:
            representative.add(match.blind_id)
    representative.update(
        a.blind_id for a in [a for a in agreed if a.blind_id not in representative]
        [:max(0, min(40, len(agreed)) - len(representative))]
    )
    priority = {a.blind_id for a in ordered if a.requires_review}
    shared = {a.blind_id for a in ordered if a.blind_id in representative
              and a.record.template_group.startswith(("contrast_a_", "contrast_b_"))}
    paired = [a for a in ordered if a.blind_id in representative and a.blind_id not in shared]
    shared.update(a.blind_id for a in paired[:max(0, 12 - len(shared))])
    shared_rows = [a for a in ordered if a.blind_id in shared]
    solo = [a for a in ordered if a.blind_id in (representative | priority) - shared]
    return representative, priority, (shared_rows + solo[::2], shared_rows + solo[1::2])


@dataclass(frozen=True)
class HumanDecision:
    reviewer_id: str
    decision: str
    tier: str
    notes: str


def read_spot_sheet(
    path: Path, assigned: Sequence[Assessment], *, completed: bool,
) -> dict[str, HumanDecision]:
    expected = {a.blind_id: a.record.prompt for a in assigned}
    judgments = {}
    for row in read_checked_csv(path, SHEET_COLUMNS):
        key = row["review_key"]
        if key in judgments or key not in expected or expected[key] != row["prompt"]:
            raise DatasetError(f"{path}: stale, unexpected or repeated review key {key}")
        reviewer, decision, tier, notes = (row[column].strip() for column in SHEET_COLUMNS[2:])
        blank = not (reviewer or decision or tier or notes)
        valid = reviewer and ((decision == "verify" and tier in TIERS and notes)
                              or (decision in {"exclude", "discuss"} and not tier and notes))
        if (completed and (not valid or decision == "discuss")) or (not completed and not (blank or valid)):
            raise DatasetError(f"{path}: incomplete or invalid human decision for {key}")
        judgments[key] = HumanDecision(reviewer, decision, tier, notes)
    if judgments.keys() != expected.keys():
        raise DatasetError(f"{path}: missing assigned rows")
    if completed and len({item.reviewer_id for item in judgments.values()}) != 1:
        raise DatasetError(f"{path}: use one reviewer identifier throughout")
    return judgments


def training_records(
    assessments: Sequence[Assessment], sheets: tuple[Path, Path],
    strict_review: dict[str, tuple[str, str]],
) -> tuple[list[PromptRecord], dict[str, str], dict[str, str]]:
    """Require completed checks and exclude unresolved or unsuitable records."""
    _, _, assigned = plan_spot_checks(assessments)
    left, right = (read_spot_sheet(path, rows, completed=True)
                   for path, rows in zip(sheets, assigned, strict=True))
    if {item.reviewer_id for item in left.values()} & {item.reviewer_id for item in right.values()}:
        raise DatasetError("Spot-check sheets require two different reviewers")
    for key in left.keys() & right.keys():
        if (left[key].decision, left[key].tier) != (right[key].decision, right[key].tier):
            raise DatasetError(f"Human decisions still disagree for {key}")
    decisions = left | right
    included, provenance, excluded = [], {}, {}
    for a in assessments:
        decision = decisions.get(a.blind_id)
        status, strict_tier = strict_review.get(a.record.id, ("unreviewed", ""))
        if status == "needs_discussion":
            raise DatasetError(f"Strict review still flags {a.record.id} for discussion")
        if decision and ((strict_tier and (decision.decision != "verify" or decision.tier != strict_tier))
                         or (status == "excluded" and decision.decision != "exclude")):
            raise DatasetError(f"Inconsistent strict and spot-check decisions for {a.record.id}")
        if status == "excluded" or (decision and decision.decision == "exclude"):
            excluded[a.record.id] = "human_excluded"
            continue
        tier = decision.tier if decision else strict_tier or a.provisional_tier
        if not tier or (a.requires_review and decision is None):
            raise DatasetError(f"Unresolved AI annotation for {a.record.id}")
        included.append(replace(a.record, tier=tier))
        provenance[a.record.id] = "human_verified" if decision or strict_tier else "ai_reviewed_only"
    included.sort(key=lambda row: row.id)
    if (validate_dataset(included).errors or len(deduplicate(included)) != len(included)
            or set(Counter(row.tier for row in included)) != set(TIERS)):
        raise DatasetError("AI-assisted dataset must be valid, unique and cover all three tiers")
    return included, provenance, excluded
