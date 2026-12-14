import csv
import json
from copy import deepcopy

import httpx
import pytest
from pydantic import ValidationError

from app.answer_validation import validate_answer
from scripts.answer_checkers import GradeRequest, VERSION, check
from scripts.benchmark_core import Config, fingerprint
from scripts.benchmark_run import run, sha
from scripts.grade_benchmark import HumanReview, audit_sample, grade_batch, record_review, write_new


def grade(answer, spec):
    return check(GradeRequest(prompt_id="fixture", response=answer, checker=spec))


@pytest.mark.parametrize(("answer", "spec", "expected"), [
    ("-15", {"expected": "-15"}, "PASS"),
    ("-.5", {"expected": "-0.50"}, "PASS"),
    ("1/4", {"expected": "0.25", "fractions": True}, "PASS"),
    ("1/4", {"expected": "0.25"}, "FAIL"),
    ("1/0", {"expected": "1", "fractions": True}, "FAIL"),
    ("4 then 12", {"expected": "12"}, "INCONCLUSIVE"),
    ("Estimated 12", {"expected": "12"}, "FAIL"),
    ("20\nAnswer: 12 kg", {"expected": "12", "unit": "kg", "prefix": "Answer:",
                           "extraction": "final_line"}, "PASS"),
    ("12 m", {"expected": "12", "unit": "kg"}, "FAIL"),
    ("8.9", {"expected": "10", "rel_tolerance": "0.1", "abs_tolerance": "1.10"}, "PASS"),
    ("8.89", {"expected": "10", "rel_tolerance": "0.1", "abs_tolerance": "1.10"}, "FAIL"),
    ("-9", {"expected": "-10", "rel_tolerance": "0.1"}, "PASS"),
    ("Infinity", {"expected": "12"}, "FAIL"),
    ("", {"expected": "12"}, "FAIL"),
])
def test_numeric(answer, spec, expected):
    result = grade(answer, {"kind": "numeric", **spec})
    assert result.status == expected
    assert result.checker_version == VERSION


@pytest.mark.parametrize("spec", [
    {"expected": "NaN"}, {"expected": "1/0", "fractions": True},
    {"expected": "1", "abs_tolerance": "-1"}, {"expected": "1e2"},
    {"expected": "1", "extraction": "regex"},
])
def test_invalid_numeric_specifications(spec):
    with pytest.raises(ValidationError):
        grade("1", {"kind": "numeric", **spec})


@pytest.mark.parametrize(("answer", "expected"), [
    ('{"rows":[{"name":"  GREEN ", "active":true}]}', "json_match"),
    ('{"rows":[{"name":"green"}]}', "missing_property"),
    ('{"rows":[{"name":"green","active":1}]}', "wrong_type"),
    ('{"rows":[{"name":"red","active":true}]}', "wrong_value"),
    ('{"rows":[{"name":"green","active":true,"extra":0}]}', "unexpected_property"),
    ('{"rows":[{"name":"green","active":true,"active":false}]}', "invalid_json"),
    ('{"rows":NaN}', "invalid_json"),
    ("{'rows': []}", "invalid_json"),
    ('```json\n{"rows":[]}\n```', "invalid_json"),
    ('Here is {"rows":[]}', "invalid_json"),
    ('[]', "wrong_type"),
])
def test_json_and_extraction(answer, expected):
    spec = {"kind": "extraction", "rule": {"type": "object", "required": {"rows": {
        "type": "array", "items": {"type": "object", "allow_extra": False, "required": {
            "name": {"type": "string", "ignore_case": True, "normalize_whitespace": True,
                     "expected_json": '"green"'},
            "active": {"type": "boolean", "expected_json": "true"},
        }},
    }}}}
    assert grade(answer, spec).code == expected


def test_json_number_precision_and_explicit_fences():
    spec = {"kind": "json", "rule": {"type": "number", "expected_json": "0.1234567890123456789"},
            "allow_fence": True}
    assert grade("```json\n0.1234567890123456789\n```", spec).status == "PASS"
    assert grade("0.1234567890123456788", spec).status == "FAIL"
    assert grade("1e400", {"kind": "json", "rule": {"type": "number"}}).status == "PASS"
    with pytest.raises(ValidationError):
        grade("true", {"kind": "json", "rule": {"type": "boolean", "expected_json": "1"}})


def test_classification_exact_text_and_runtime_isolation():
    spec = {"kind": "classification", "expected": "Green", "alternatives": ["Active state"]}
    assert grade("green", spec).status == "FAIL"
    spec |= {"ignore_case": True, "normalize_whitespace": True}
    assert grade("  ACTIVE  state  ", spec).status == "PASS"
    assert grade("Green; Inactive", spec).status == "FAIL"
    assert grade("done\nokay", {"kind": "exact_text", "expected": "done\nokay"}).status == "PASS"
    assert validate_answer("green", None).status == "UNVERIFIED"
    with pytest.raises(ValidationError):
        grade("Green", {"kind": "classification", "expected": "Green; Inactive"})


@pytest.mark.parametrize(("changes", "answer"), [
    ({"prefix": "OPEN"}, "CLOSED"),
    ({"suffix": "."}, "Missing"),
    ({"required_phrases": ["green"]}, "red"),
    ({"forbidden_phrases": ["red"]}, "red"),
    ({"words": {"minimum": 2, "maximum": 2}}, "one"),
    ({"lines": {"minimum": 2, "maximum": 2}}, "one"),
    ({"list_items": {"minimum": 1, "maximum": 1}}, "-- not a list item"),
    ({"format": "json_only"}, "one"),
    ({"format": "no_markdown_fence"}, "~~~\nitem\n~~~"),
])
def test_instructions(changes, answer):
    result = grade(answer, {"kind": "instructions", **changes})
    assert result.status == "FAIL"
    assert not all(result.evidence["checks"].values())


def test_instruction_counting_and_composite_precedence():
    instructions = {"kind": "instructions", "prefix": "- ", "suffix": "green",
                    "words": {"minimum": 4, "maximum": 4},
                    "lines": {"minimum": 2, "maximum": 2},
                    "list_items": {"minimum": 2, "maximum": 2}}
    assert grade("- blue\n1. green", instructions).status == "PASS"
    manual = {"kind": "manual", "reason": "Open-ended reasoning"}
    spec = {"kind": "composite", "requirements": [instructions, manual]}
    assert grade("- blue\n1. green", spec).status == "INCONCLUSIVE"
    result = grade("one", spec)
    assert result.status == "FAIL"
    assert [row["status"] for row in result.evidence["requirements"]] == ["FAIL", "INCONCLUSIVE"]
    assert grade("", manual).code == "manual_review_required"


@pytest.fixture
def synthetic_run(tmp_path, monkeypatch):
    first = "State the number of miniature windows on the synthetic ceramic lantern. It has 17."
    second = "Explain in a sentence why the fictional lantern is memorable."
    csv_path = tmp_path / "prompts.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["prompt_id", "prompt", "category", "expected_answer"])
        writer.writerows([["n", first, "simple", "private reference"], ["m", second, "medium", "private rubric"]])
    models = {f"fixture:{n}": str(n) * 64 for n in (1, 2, 3)}
    # The runner CLI is paired. Exercise future-sized manifests through its run interface.
    cfg = Config.model_construct(**(Config().model_dump() | {"models": list(models)}))
    monkeypatch.setattr("scripts.benchmark_run.leakage", lambda rows, prior: {"flags": []})
    monkeypatch.setattr("scripts.benchmark_hardware.hardware_snapshot", lambda *args: {})
    monkeypatch.setattr("scripts.benchmark_hardware.observation", lambda *args: {})

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": tag, "digest": digest}
                                                        for tag, digest in models.items()]})
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "fixture"})
        body = json.loads(request.content)
        assert "private reference" not in request.content.decode()
        assert "private rubric" not in request.content.decode()
        if body["model"] == "fixture:3" and body["prompt"] == first:
            raise httpx.ReadTimeout("controlled timeout")
        answer = ("17" if body["model"] == "fixture:1" else "18") if body["prompt"] == first else "A handmade finish."
        return httpx.Response(200, json={"model": body["model"], "done": True,
                                        "done_reason": "stop", "response": answer})

    results = tmp_path / "results.jsonl"
    with httpx.Client(base_url="http://localhost", transport=httpx.MockTransport(handler)) as client:
        run(client, csv_path, results, cfg)
    reference = tmp_path / "spec.json"
    write_new(reference, {"version": "m05-c-spec-v1", "input_sha256": sha(csv_path), "prompts": {
        "n": {"prompt_sha256": fingerprint(first), "verified_by": "fixture reviewer",
              "checker": {"kind": "numeric", "expected": "17"}},
        "m": {"prompt_sha256": fingerprint(second), "verified_by": "fixture reviewer",
              "checker": {"kind": "manual", "reason": "Open-ended explanation"}},
    }})
    return results, reference


def test_runner_batch_audit_review_and_source_preservation(synthetic_run):
    results, reference = synthetic_run
    manifest = results.with_suffix(".jsonl.manifest.json")
    originals = [(path, path.read_bytes()) for path in (results, manifest, reference)]
    bundle, records = grade_batch(results, reference)
    assert bundle == grade_batch(results, reference)[0]
    assert bundle["summary_latest"] == {"PASS": 1, "FAIL": 1, "INCONCLUSIVE": 0,
                                        "MANUAL_REVIEW": 3, "INFRASTRUCTURE": 1}
    assert sorted(row["suitability_label"] for row in bundle["grades"]
                  if row["suitability_label"] is not None) == [0, 1]
    assert all(row["checker_version"] == VERSION for row in bundle["grades"])
    assert all(row["model_digest"] and row["experiment_sha256"] == bundle["experiment_sha256"]
               for row in bundle["grades"])
    assert all("response" not in row and "specification" not in row for row in bundle["grades"])
    audit = audit_sample(bundle, records, seed=42, percent=10)
    assert audit == audit_sample(bundle, records, seed=42, percent=10)
    assert len(audit["samples"]) == 1
    grade_id = audit["samples"][0]["grade_id"]
    review = HumanReview(audit_sha256=fingerprint(audit), reviewer_id="audit reviewer",
                         decisions=[{"grade_id": grade_id, "status": "INCONCLUSIVE", "reason": "Review again."}])
    original = deepcopy(bundle)
    corrections = record_review(bundle, audit, review)
    assert corrections["decisions"][0]["status"] == "INCONCLUSIVE"
    assert bundle == original
    assert all(path.read_bytes() == data for path, data in originals)


@pytest.mark.parametrize("corrupt", ["duplicate", "digest", "prompt", "missing", "bad_spec"])
def test_batch_fails_closed_for_invalid_sources(synthetic_run, corrupt):
    results, specs = synthetic_run
    lines = results.read_text(encoding="utf-8").splitlines()
    if corrupt == "duplicate":
        lines.insert(1, lines[0])
    elif corrupt in {"digest", "prompt"}:
        row = json.loads(lines[0])
        row["model_digest" if corrupt == "digest" else "prompt"] = "changed"
        lines[0] = json.dumps(row)
    elif corrupt == "missing":
        lines.pop()
    else:
        data = json.loads(specs.read_text(encoding="utf-8"))
        data["prompts"].pop("n")
        specs.write_text(json.dumps(data), encoding="utf-8")
    results.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        grade_batch(results, specs)



def update_attempt_fixture(results, rows):
    results.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    manifest_path = results.with_suffix(".jsonl.manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    latest_statuses = {(row["phase"], row["model"], row["prompt_id"]): row["status"] for row in rows}
    manifest["latest_statuses"] = list(latest_statuses.values())
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def test_retries_and_incomplete_generation_remain_separate(synthetic_run):
    results, specs = synthetic_run
    rows = [json.loads(line) for line in results.read_text(encoding="utf-8").splitlines()]
    timeout = next(row for row in rows if row["status"] == "timeout")
    rows.append(timeout | {"attempt": 2, "status": "truncated", "raw_response": "17",
                           "done": True, "truncated": True, "finish_reason": "length"})
    update_attempt_fixture(results, rows)
    bundle, _ = grade_batch(results, specs)
    timeout, truncated = [grade for grade in bundle["grades"] if grade["model"] == "fixture:3"
                          and grade["prompt_id"] == "n"]
    assert (timeout["is_latest"], timeout["disposition"]) == (False, "INFRASTRUCTURE")
    assert (truncated["is_latest"], truncated["disposition"]) == (True, "INCONCLUSIVE")
    assert timeout["suitability_label"] is truncated["suitability_label"] is None
    assert bundle["summary_latest"]["INCONCLUSIVE"] == 1


def test_output_creation_is_exclusive(tmp_path):
    output = tmp_path / "grades.json"
    write_new(output, {"data": "original"})
    with pytest.raises(FileExistsError):
        write_new(output, {"data": "replacement"})
    assert json.loads(output.read_text(encoding="utf-8")) == {"data": "original"}


def test_batch_rejects_retry_after_completed_response(synthetic_run):
    results, specs = synthetic_run
    rows = [json.loads(line) for line in results.read_text(encoding="utf-8").splitlines()]
    failed_answer = next(row for row in rows if row["raw_response"] == "18")
    rows.append(failed_answer | {"attempt": 2, "raw_response": "17"})
    update_attempt_fixture(results, rows)
    with pytest.raises(ValueError, match="retries a terminal outcome"):
        grade_batch(results, specs)


def test_batch_rejects_missing_latest_retry(synthetic_run):
    results, specs = synthetic_run
    rows = [json.loads(line) for line in results.read_text(encoding="utf-8").splitlines()]
    timeout = next(row for row in rows if row["status"] == "timeout")
    rows.append(timeout | {"attempt": 2, "status": "truncated", "raw_response": "17"})
    update_attempt_fixture(results, rows)
    results.write_text("".join(json.dumps(row) + "\n" for row in rows[:-1]), encoding="utf-8")
    with pytest.raises(ValueError, match="does not match the finished manifest"):
        grade_batch(results, specs)


@pytest.mark.parametrize("status", ["completed", "truncated", "unknown"])
def test_missing_response_is_infrastructure_even_for_answer_bearing_status(synthetic_run, status):
    results, specs = synthetic_run
    rows = [json.loads(line) for line in results.read_text(encoding="utf-8").splitlines()]
    affected = next(row for row in rows if row["raw_response"] == "18")
    affected.update(status=status, raw_response=None)
    update_attempt_fixture(results, rows)
    bundle, _ = grade_batch(results, specs)
    grade = next(grade for grade in bundle["grades"] if grade["prompt_id"] == affected["prompt_id"]
                 and grade["model"] == affected["model"])
    assert grade["execution_status"] == status
    assert grade["disposition"] == "INFRASTRUCTURE"
    assert grade["infrastructure_reason"] == "malformed_inference_record"
    assert grade["suitability_label"] is None
