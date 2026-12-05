"""Descriptive diagnostics for candidate data. No classifier is fitted."""

import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import astuple
from pathlib import Path
from statistics import mean, median, pstdev, quantiles

from app.classifier.dataset import TASKS, TIERS, DatasetError, DatasetValidation, PromptRecord, normalize_prompt

DATASET_VERSION = "m04-v2"
RUBRIC_VERSION = "2.0"
VERBS = "define explain compare calculate design implement analyze evaluate prove optimize".split()
WORD = re.compile(r"\b\w+(?:['’-]\w+)*\b")


def fingerprint(records: Sequence[PromptRecord]) -> str:
    """Hash ordered field values independently of CSV quoting and line endings."""
    content = json.dumps([astuple(row) for row in records], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _describe(values: list[int]) -> dict[str, object]:
    if not values:
        return dict.fromkeys(("min", "max", "mean", "median", "population_sd", "quartiles"))
    return {
        "min": min(values), "max": max(values), "mean": mean(values), "median": median(values),
        "population_sd": pstdev(values),
        "quartiles": quantiles(values, n=4, method="inclusive") if len(values) > 1 else values * 3,
    }


def diagnostics(
    records: Sequence[PromptRecord], validation: DatasetValidation,
) -> dict[str, object]:
    """Tabulate group sizes, lengths and token or formatting incidence by tier."""
    chars: dict[str, list[int]] = defaultdict(list)
    words: dict[str, list[int]] = defaultdict(list)
    char_bands = {band: Counter() for band in ("0–79", "80–159", "160+")}
    word_bands = {band: Counter() for band in ("0–11", "12–24", "25+")}
    features: dict[str, Counter[str]] = defaultdict(Counter)
    terms: dict[str, Counter[str]] = defaultdict(Counter)
    bigrams: dict[str, Counter[str]] = defaultdict(Counter)
    for record in records:
        prompt = record.prompt
        tier = record.tier
        tokens = WORD.findall(prompt.casefold())
        char_count, word_count = len(prompt), len(tokens)
        chars[tier].append(char_count)
        words[tier].append(word_count)
        char_bands["0–79" if char_count < 80 else "80–159" if char_count < 160 else "160+"][tier] += 1
        word_bands["0–11" if word_count < 12 else "12–24" if word_count < 25 else "25+"][tier] += 1
        for term in set(tokens):
            terms[term][tier] += 1
        for pair in set(zip(tokens, tokens[1:])):
            bigrams[" ".join(pair)][tier] += 1
        for name, present in {
            "digit": re.search(r"\d", prompt),
            "math_symbol": re.search(r"[=+×÷≤≥^]", prompt),
            "question_mark": "?" in prompt,
            "multiple_sentence_markers": len(re.findall(r"[.!?](?:\s|$)", prompt)) > 1,
            "bullet_line": re.search(r"(?m)^\s*(?:[-*]|\d+\.)\s", prompt),
            "code_marker": re.search(r"`|\b\w+\([^)]*\)|\b(?:def|SELECT)\s", prompt),
            "output_format_request": re.search(r"\b(?:json|csv|markdown|return only|just the|bullet)\b", prompt, re.I),
            "technical_terms_sample": re.search(r"\b(?:replication|schema|idempotent|concurrency|algorithm|sql|python|probability)\b", prompt, re.I),
            "tier_words": re.search(r"\b(?:simple|medium|complex)\b", prompt, re.I),
        }.items():
            features[name][tier] += bool(present)
    group_sizes = Counter(row.template_group for row in records if row.template_group.strip())
    invalid = {row for issue in validation.errors for row in issue.rows}

    def report_bands(bands: dict[str, Counter]) -> dict[str, object]:
        return {
            "tier_counts": {key: {tier: counts[tier] for tier in TIERS} for key, counts in bands.items()},
            "in_sample_majority_fraction": (
                sum(max(counts.values(), default=0) for counts in bands.values()) / len(records)
                if records else None
            ),
        }

    def concentrated(items: dict[str, Counter[str]]) -> dict[str, Counter[str]]:
        return {key: counts for key, counts in sorted(items.items())
                if sum(counts.values()) >= 5 and max(counts.values()) / sum(counts.values()) >= 0.8}

    return {
        "valid_records": len(records) - len(invalid),
        "malformed_records": 0,  # Only produced after strict CSV parsing succeeds.
        "duplicate_id_groups": sum(issue.code == "duplicate_id" for issue in validation.errors),
        "normalized_duplicate_prompts_beyond_exact": (
            len({row.prompt for row in records if normalize_prompt(row.prompt)})
            - len({normalize_prompt(row.prompt) for row in records if normalize_prompt(row.prompt)})
        ),
        "character_statistics": {tier: _describe(chars[tier]) for tier in TIERS},
        "word_statistics": {tier: _describe(words[tier]) for tier in TIERS},
        "character_bands": report_bands(char_bands),
        "word_bands": report_bands(word_bands),
        "verb_incidence": {verb: {tier: terms[verb][tier] for tier in TIERS} for verb in VERBS},
        "concentrated_unigrams": concentrated(terms),
        "concentrated_bigrams": concentrated(bigrams),
        "format_incidence": dict(features),
        "group_size_distribution": dict(Counter(group_sizes.values())),
        "singleton_groups": sum(size == 1 for size in group_sizes.values()),
        "multi_record_groups": {group: size for group, size in sorted(group_sizes.items()) if size > 1},
        "cross_group_similarity": [
            {"ids": [records[i - 1].id for i in issue.rows], "detail": issue.detail}
            for issue in validation.warnings if issue.code == "similar_prompt"
            and len({records[i - 1].template_group for i in issue.rows}) > 1
        ],
    }


def validate_families(path: Path, records: Sequence[PromptRecord]) -> dict[str, object]:
    """Require documented membership and type-specific tier consistency."""
    try:
        families = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise DatasetError(f"Invalid family metadata: {path}") from error
    actual: dict[str, dict[str, str]] = defaultdict(dict)
    for record in records:
        actual[record.template_group][record.id] = record.tier
    multi = {group for group, members in actual.items() if len(members) > 1}
    if not isinstance(families, dict) or set(families) != multi:
        raise DatasetError("Family metadata must cover exactly the multi-record groups")
    for group, entry in families.items():
        if not isinstance(entry, dict):
            raise DatasetError(f"Malformed metadata for family {group}")
        members, kind, rationale = entry.get("members"), entry.get("type"), entry.get("rationale")
        if (not isinstance(members, list) or not all(isinstance(i, str) for i in members)
                or sorted(members) != sorted(actual[group]) or kind not in ("Type A", "Type B", "family")
                or not isinstance(rationale, str) or not rationale.strip()):
            raise DatasetError(f"Invalid membership, type or rationale for family {group}")
        tiers = set(actual[group].values())
        if (kind == "Type A" and len(tiers) != 1) or (kind == "Type B" and len(tiers) < 2):
            raise DatasetError(f"Unexpected tier pattern for {group}")
    return families


def export_calibration(path: Path, records: Sequence[PromptRecord]) -> None:
    """Create a blind 26-row sheet and mark another 13 rows for independent review."""
    pools: dict[tuple[str, str], list[PromptRecord]] = defaultdict(list)
    for record in records:
        pools[record.task, record.tier].append(record)
    selected = []
    for index, task in enumerate(TASKS):
        for offset, phase in enumerate(("calibration", "calibration", "double_review")):
            tier = TIERS[(index + offset) % len(TIERS)]
            group = pools[task, tier]
            if not group:
                raise DatasetError(f"Missing calibration coverage for {task}/{tier}")
            selected.append((phase, sorted(group, key=lambda row: (row.id, row.prompt))[index % len(group)]))
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("id", "prompt", "phase", "reviewer_id", "assigned_tier", "notes"))
        for phase, record in sorted(selected, key=lambda item: (item[0], hashlib.sha256(item[1].id.encode()).digest())):
            writer.writerow((record.id, record.prompt, phase, "", "", ""))
