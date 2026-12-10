"""Validate the approved M04 snapshot and freeze group-aware membership."""
import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sklearn.model_selection import GroupShuffleSplit

from app.classifier.dataset import COLUMNS, TIERS, DatasetError, PromptRecord, normalize_prompt, validate_dataset
from app.classifier.dataset_annotation import read_checked_csv
from app.classifier.dataset_quality import fingerprint

ROOT = Path(__file__).resolve().parents[2]
SEED = 42
PARTITIONS = ("train", "validation", "test")
FRACTIONS = (0.70, 0.15, 0.15)
PROVENANCE = ("human_verified", "ai_reviewed_only")
SPLIT_METHOD = "group-shuffle-64x8-marginal-balance-v1"


@dataclass(frozen=True)
class SnapshotIdentity:
    version: str
    csv_sha256: str
    ordered_sha256: str


AUTHORIZED = SnapshotIdentity(
    "m04-v3-ai-assisted-95fa8d9c5a68",
    "a2f3b5235f86722da88a036735cdc44485deef0a28a4b0292a1c87bbd660e982",
    "95fa8d9c5a6830e0a4d2aec5d557a910851d2b532859993f2cf130f783a52f7a",
)


@dataclass(frozen=True)
class TrainingExample:
    record: PromptRecord
    provenance: str


def read_object(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise DatasetError(f"Cannot read JSON manifest {path}: {error}") from error
    if not isinstance(value, dict):
        raise DatasetError(f"Expected a JSON object in {path}")
    return value


def load_verified_snapshot(
    csv_path: Path, manifest_path: Path, identity: SnapshotIdentity = AUTHORIZED,
) -> tuple[list[TrainingExample], dict]:
    manifest = read_object(manifest_path)
    try:
        csv_hash = hashlib.sha256(csv_path.read_bytes()).hexdigest()
        raw = read_checked_csv(csv_path, (*COLUMNS, "label_provenance"))
    except OSError as error:
        raise DatasetError(f"Cannot read training CSV {csv_path}: {error}") from error
    if (manifest.get("authorization") != "explicit_ai_assisted_export_flag"
            or manifest.get("version") != identity.version
            or csv_hash != identity.csv_sha256 or csv_hash != manifest.get("export_csv_sha256")):
        raise DatasetError("Training CSV does not match the authorized snapshot or manifest")
    examples = [TrainingExample(PromptRecord(**{name: row[name] for name in COLUMNS}),
                                row["label_provenance"]) for row in raw]
    records = [row.record for row in examples]
    result = validate_dataset(records)
    provenance = Counter(row.provenance for row in examples)
    excluded = manifest.get("excluded")
    if (result.errors or len({normalize_prompt(r.prompt) for r in records}) != len(records)
            or {r.tier for r in records} != set(TIERS)
            or not provenance.keys() <= set(PROVENANCE)
            or dict(provenance) != manifest.get("provenance_counts")
            or len(records) != manifest.get("included")
            or not isinstance(excluded, dict)
            or any(value != "human_excluded" for value in excluded.values())
            or {r.id for r in records} & excluded.keys()):
        raise DatasetError("Invalid records, labels, provenance or exclusions in the frozen dataset")
    if fingerprint(records) != identity.ordered_sha256 or identity.ordered_sha256 != manifest.get("ordered_records_sha256"):
        raise DatasetError("Ordered-record fingerprint does not match the authorized snapshot")
    return examples, manifest


def check_template_families(examples: Sequence[TrainingExample], path: Path) -> None:
    families = read_object(path)
    retained: dict[str, dict[str, str]] = defaultdict(dict)
    for example in examples:
        row = example.record
        retained[row.template_group][row.id] = row.tier
    if any(group not in families for group, members in retained.items() if len(members) > 1):
        raise DatasetError("An observed multi-record group has no documented family")
    present = {example.record.id for example in examples}
    for group, family in families.items():
        members = set(family["members"])
        actual = retained[group]
        if set(actual) != members & present:
            raise DatasetError(f"Frozen template-family membership differs for {group}")
        tiers = set(actual.values())
        if ((family["type"] == "Type A" and len(tiers) > 1)
                or (family["type"] == "Type B" and set(actual) == members and len(tiers) < 2)):
            raise DatasetError(f"Frozen contrast labels differ from family contract for {group}")


def _membership_hash(partitions: dict[str, list[str]], identity: SnapshotIdentity, seed: int) -> str:
    payload = {"dataset_sha256": identity.ordered_sha256, "seed": seed, "partitions": partitions,
               "method": SPLIT_METHOD}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def verify_split(
    split: dict, examples: Sequence[TrainingExample], identity: SnapshotIdentity = AUTHORIZED,
    seed: int = SEED,
) -> dict[str, list[TrainingExample]]:
    memberships = split.get("partitions")
    if (split.get("dataset_version") != identity.version
            or split.get("dataset_sha256") != identity.ordered_sha256 or split.get("seed") != seed
            or split.get("method") != SPLIT_METHOD or not isinstance(memberships, dict)
            or set(memberships) != set(PARTITIONS)
            or any(not isinstance(ids, list) or not all(isinstance(i, str) for i in ids)
                   for ids in memberships.values())):
        raise DatasetError("Frozen split metadata does not match the requested snapshot and seed")
    if split.get("split_sha256") != _membership_hash(memberships, identity, seed):
        raise DatasetError("Frozen split fingerprint mismatch")
    by_id = {e.record.id: e for e in examples}
    combined = [i for name in PARTITIONS for i in memberships[name]]
    if len(combined) != len(by_id) or set(combined) != set(by_id):
        raise DatasetError("Frozen split has missing or repeated record IDs")
    partitions = {name: [by_id[i] for i in memberships[name]] for name in PARTITIONS}
    groups: dict[str, str] = {}
    prompts: dict[str, str] = {}
    for name, rows in partitions.items():
        if {r.record.tier for r in rows} != set(TIERS):
            raise DatasetError(f"{name} has insufficient coverage for three-class evaluation")
        for example in rows:
            row = example.record
            if (groups.setdefault(row.template_group, name) != name
                    or prompts.setdefault(normalize_prompt(row.prompt), name) != name):
                raise DatasetError("A template group or normalized prompt crosses partitions")
    return partitions


def create_split(
    examples: Sequence[TrainingExample], identity: SnapshotIdentity = AUTHORIZED, seed: int = SEED,
) -> dict:
    """Choose membership from metadata alone. No candidates are evaluated by a model."""
    rows = sorted(examples, key=lambda e: e.record.id)
    groups = [e.record.template_group for e in rows]
    totals = Counter(key for e in rows for key in (e.record.tier, e.provenance))
    outer = GroupShuffleSplit(n_splits=64, test_size=0.30, random_state=seed)
    best: tuple[float, tuple[tuple[str, ...], ...]] | None = None
    try:
        for candidate, (train, rest) in enumerate(outer.split(rows, groups=groups)):
            inner = GroupShuffleSplit(n_splits=8, test_size=0.50, random_state=seed + 1 + candidate)
            for left, right in inner.split(rest, groups=[groups[i] for i in rest]):
                portions = [[rows[i] for i in indices] for indices in (train, rest[left], rest[right])]
                if any({e.record.tier for e in portion} != set(TIERS) for portion in portions):
                    continue
                score = 0.0
                for portion, fraction in zip(portions, FRACTIONS, strict=True):
                    counts = Counter(key for e in portion for key in (e.record.tier, e.provenance))
                    score += ((len(portion) - len(rows) * fraction) / (len(rows) * fraction)) ** 2
                    score += sum(((counts[key] - total * fraction) / (total * fraction)) ** 2
                                 for key, total in totals.items())
                ids = tuple(tuple(sorted(e.record.id for e in portion)) for portion in portions)
                if best is None or (score, ids) < best:
                    best = (score, ids)
    except ValueError as error:
        raise DatasetError(f"Insufficient groups for a three-way split: {error}") from error
    if best is None:
        raise DatasetError("No three-way grouped split with all classes was found")
    membership = {name: list(ids) for name, ids in zip(PARTITIONS, best[1], strict=True)}
    metadata = {"dataset_version": identity.version, "dataset_sha256": identity.ordered_sha256,
                "seed": seed, "method": SPLIT_METHOD, "partitions": membership,
                "split_sha256": _membership_hash(membership, identity, seed)}
    verify_split(metadata, examples, identity, seed)
    return metadata


def partition_summary(partitions: dict[str, list[TrainingExample]]) -> dict:
    return {name: {"records": len(rows), "tiers": dict(Counter(row.record.tier for row in rows)),
                   "provenance": dict(Counter(row.provenance for row in rows)),
                   "groups": len({row.record.template_group for row in rows})}
            for name, rows in partitions.items()}


def write_json_exclusive(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(payload, stream, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")


def load_or_freeze_split(path: Path, examples: Sequence[TrainingExample], seed: int = SEED) -> tuple[dict, dict]:
    if path.exists():
        split = read_object(path)
    else:
        split = create_split(examples, seed=seed)
        split["summary"] = partition_summary(verify_split(split, examples, seed=seed))
        write_json_exclusive(path, split)
    return split, verify_split(split, examples, seed=seed)
