"""Offline grading and private, reproducible human audit exports."""
import argparse
import json
import random
from collections import Counter, defaultdict
from dataclasses import asdict
from hashlib import sha256
from math import ceil
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from scripts.answer_checkers import (
    VERSION, Checker, GradeRequest, Specification, check, decode_json, requires_manual,
)
from scripts.benchmark_core import fingerprint
from scripts.benchmark_run import RETRYABLE, locked, read_history, sha

Hash = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
EXECUTION_FAILURES = {
    "timeout", "connection_failure", "http_error", "missing_model", "insufficient_memory",
    "interrupted", "invalid_response", "inference_error",
}


class PromptSpec(Specification):
    prompt_sha256: Hash
    verified_by: str = Field(min_length=1, pattern=r"\S")
    checker: Checker


class GradingSpec(Specification):
    version: Literal["m05-c-spec-v1"]
    input_sha256: Hash
    prompts: dict[str, PromptSpec] = Field(min_length=1)


class Correction(Specification):
    grade_id: Hash
    status: Literal["PASS", "FAIL", "INCONCLUSIVE"]
    reason: str = Field(min_length=1, pattern=r"\S")


class HumanReview(Specification):
    audit_sha256: Hash
    reviewer_id: str = Field(min_length=1, pattern=r"\S")
    decisions: list[Correction] = Field(min_length=1)


def load_json(path: Path) -> dict:
    data = decode_json(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Expected an object")
    return data


def write_new(path: Path, value: dict) -> None:
    payload = json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    with path.open("x", encoding="utf-8", newline="\n") as file:
        file.write(payload)


def source_rows(results: Path, specs: GradingSpec) -> tuple[dict, list[dict], str, str]:
    manifest_path = Path(str(results) + ".manifest.json")
    with locked(results):
        manifest = load_json(manifest_path)
        if manifest["status"] != "finished":
            raise ValueError("Finish the benchmark before grading")
        rows = read_history(results)
        source_sha = sha(results)
        manifest_sha = sha(manifest_path)
    experiment = manifest["experiment"]
    if experiment["input_sha256"] != specs.input_sha256:
        raise ValueError("Checker specification is bound to a different input CSV")
    if experiment["mode"] not in {"pilot", "smoke"}:
        raise ValueError("This command grades completed benchmark runs")
    prompts, models = experiment["prompt_ids"], experiment["models"]
    expected = {("benchmark", model, prompt_id) for model in models for prompt_id in prompts}
    order = [tuple(key) for key in manifest["execution_order"]]
    if (not expected or len(prompts) != len(set(prompts)) or len(order) != len(expected)
            or set(order) != expected or set(specs.prompts) != set(prompts)):
        raise ValueError("Checker specifications and experiment schedule must cover the exact prompt set")
    return manifest, rows, source_sha, manifest_sha


def grade_attempt(row: dict, spec: PromptSpec) -> tuple[str, dict | None, bool]:
    status, answer = row.get("status"), row.get("raw_response")
    if not isinstance(status, str) or status in EXECUTION_FAILURES:
        return "INFRASTRUCTURE", None, False
    if not isinstance(answer, str):
        return "INFRASTRUCTURE", None, False
    if status == "completed" and (
        row.get("done") is not True or row.get("finish_reason") != "stop"
        or row.get("truncated") is not False
    ):
        return "INFRASTRUCTURE", None, False
    if status in {"unknown", "truncated"}:
        return "INCONCLUSIVE", {
            "status": "INCONCLUSIVE", "code": "incomplete_generation",
            "explanation": "A known complete generation is required for binary grading.",
            "checker_version": VERSION, "evidence": {},
        }, False
    if status != "completed":
        return "INFRASTRUCTURE", None, False
    result = check(GradeRequest(prompt_id=row["prompt_id"], response=answer, checker=spec.checker))
    manual = requires_manual(spec.checker)
    disposition = "MANUAL_REVIEW" if manual and result.status == "INCONCLUSIVE" else result.status
    return disposition, asdict(result), manual


def grade_batch(results: Path, spec_path: Path) -> tuple[dict, dict[str, dict]]:
    # Keep the file hash tied to the exact bytes parsed, even when an editor replaces it.
    spec_bytes = spec_path.read_bytes()
    specs = GradingSpec.model_validate(decode_json(spec_bytes.decode("utf-8-sig")))
    manifest, rows, source_sha, manifest_sha = source_rows(results, specs)
    # Existing experiment fingerprints use native JSON floats.
    experiment = manifest["experiment"]
    experiment = json.loads(json.dumps(experiment, default=float))
    if fingerprint(experiment["config"]) != experiment["config_sha256"]:
        raise ValueError("Experiment configuration fingerprint mismatch")
    exp_hash = fingerprint(experiment)
    expected = {tuple(key) for key in manifest["execution_order"]}
    latest: dict[tuple, dict] = {}
    records: dict[str, dict] = {}
    grades = []
    for row in rows:
        key = row["phase"], row["model"], row["prompt_id"]
        if key not in expected or row["run_id"] != manifest["run_id"]:
            raise ValueError("Attempt has an unexpected run, model, prompt or phase")
        spec = specs.prompts[row["prompt_id"]]
        attempt = row["attempt"]
        model_digest = experiment["models"][row["model"]]
        previous = latest.get(key)
        expected_attempt = previous["attempt"] + 1 if previous is not None else 1
        if type(attempt) is not int or attempt != expected_attempt:
            raise ValueError("Duplicate, conflicting or out-of-order grade source")
        if previous is not None and previous.get("status") not in RETRYABLE:
            raise ValueError("Attempt history retries a terminal outcome")
        if (row["model_digest"] != model_digest or row["config_sha256"] != experiment["config_sha256"]
                or fingerprint(row["prompt"]) != spec.prompt_sha256
                or row["prompt_sha256"] != spec.prompt_sha256
                or row["identity"] != fingerprint([row["prompt"], row["model"], model_digest, experiment])):
            raise ValueError("Attempt fingerprint, digest or specification mismatch")
        latest[key] = row
        grade_id = fingerprint([manifest["run_id"], exp_hash, *key, attempt])
        disposition, result, manual = grade_attempt(row, spec)
        status = row.get("status")
        failure_reason = None
        if disposition == "INFRASTRUCTURE":
            failure_reason = (status if isinstance(status, str) and status in EXECUTION_FAILURES
                              else "malformed_inference_record")
        grade = {
            "grade_id": grade_id, "run_id": manifest["run_id"], "experiment_sha256": exp_hash,
            "prompt_id": row["prompt_id"], "prompt_sha256": spec.prompt_sha256,
            "model": row["model"], "model_digest": model_digest, "phase": row["phase"],
            "attempt": attempt, "attempt_identity": row["identity"],
            "execution_status": status if isinstance(status, str) else None, "infrastructure_reason": failure_reason,
            "checker": spec.checker.kind, "checker_version": VERSION, "verified_by": spec.verified_by,
            "record_sha256": fingerprint(row), "disposition": disposition,
            "manual_review_required": manual, "result": result,
        }
        grades.append(grade)
        records[grade_id] = {"prompt": row["prompt"], "response": row.get("raw_response"),
                             "specification": spec.model_dump(mode="json")}
    if set(latest) != expected:
        raise ValueError("Finished run is missing scheduled attempts")
    if manifest["latest_statuses"] != [row.get("status") for row in latest.values()]:
        raise ValueError("Attempt history does not match the finished manifest")
    counts = Counter()
    for grade in grades:
        key = grade["phase"], grade["model"], grade["prompt_id"]
        is_latest = grade["attempt"] == latest[key]["attempt"]
        disposition = grade["disposition"]
        grade["is_latest"] = is_latest
        grade["suitability_label"] = int(disposition == "PASS") if (
            is_latest and disposition in {"PASS", "FAIL"}
        ) else None
        if is_latest:
            counts[disposition] += 1
    summary = {name: counts[name] for name in ("PASS", "FAIL", "INCONCLUSIVE", "MANUAL_REVIEW", "INFRASTRUCTURE")}
    return {"version": VERSION, "experiment_sha256": exp_hash, "source_sha256": source_sha,
            "manifest_sha256": manifest_sha, "spec_sha256": sha256(spec_bytes).hexdigest(),
            "summary_latest": summary, "grades": grades}, records


def audit_sample(bundle: dict, records: dict[str, dict], *, seed: int, percent: int) -> dict:
    if not 1 <= percent <= 100:
        raise ValueError("Audit percentage must be between 1 and 100")
    groups = defaultdict(list)
    for row in bundle["grades"]:
        if row["suitability_label"] is not None:
            groups[row["checker"], row["model"], row["disposition"]].append(row)
    rng = random.Random(seed)
    keys = sorted(groups)
    rng.shuffle(keys)
    for key in keys:
        groups[key].sort(key=lambda row: row["grade_id"])
        rng.shuffle(groups[key])
    populated = sum(map(len, groups.values()))
    target = ceil(populated * percent / 100)
    rows = []
    while len(rows) < target:
        for key in keys:
            if groups[key]:
                rows.append(groups[key].pop())
            if len(rows) == target:
                break
    return {
        "version": VERSION, "grading_sha256": fingerprint(bundle), "seed": seed, "percent": percent,
        "eligible_count": populated,
        "samples": [{**row, **records[row["grade_id"]], "human_status": None, "human_notes": None}
                    for row in rows],
    }


def record_review(bundle: dict, audit: dict, review: HumanReview) -> dict:
    if audit["grading_sha256"] != fingerprint(bundle) or review.audit_sha256 != fingerprint(audit):
        raise ValueError("Review is not bound to the original grade and audit bundles")
    eligible = {row["grade_id"]: row for row in bundle["grades"] if row["suitability_label"] is not None}
    sampled = {row["grade_id"] for row in audit["samples"]}
    ids = [decision.grade_id for decision in review.decisions]
    if len(ids) != len(set(ids)) or not set(ids) <= (sampled & eligible.keys()):
        raise ValueError("Duplicate correction or grade outside the automatic sample")
    decisions = []
    for decision in review.decisions:
        original = eligible[decision.grade_id]
        decisions.append(decision.model_dump() | {"automatic_status": original["disposition"],
                                                  "automatic_label": original["suitability_label"]})
    return {"version": VERSION, "grading_sha256": fingerprint(bundle), "audit_sha256": review.audit_sha256,
            "reviewer_id": review.reviewer_id, "decisions": decisions}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("grade", "audit"):
        cli = commands.add_parser(command)
        cli.add_argument("--results", type=Path, required=True)
        cli.add_argument("--spec", type=Path, required=True)
        cli.add_argument("--output", type=Path, required=True)
        if command == "audit":
            cli.add_argument("--seed", type=int, default=42)
            cli.add_argument("--percent", type=int, default=10)
    review = commands.add_parser("record-review")
    for name in ("grades", "audit", "review", "output"):
        review.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "record-review":
            result = record_review(load_json(args.grades), load_json(args.audit),
                                   HumanReview.model_validate(load_json(args.review)))
        else:
            result, records = grade_batch(args.results, args.spec)
            if args.command == "audit":
                result = audit_sample(result, records, seed=args.seed, percent=args.percent)
        write_new(args.output, result)
        if args.command == "grade":
            print(json.dumps(result["summary_latest"], sort_keys=True))
        if args.command == "audit":
            print(f"Selected {len(result['samples'])} of {result['eligible_count']} automatic grades")
            print("Audit SHA-256:", fingerprint(result))
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
        # Input fields may contain private responses or reference answers.
        parser.exit(1, f"Offline grading failed ({type(exc).__name__}); check input files and schemas.\n")


if __name__ == "__main__":
    main()
