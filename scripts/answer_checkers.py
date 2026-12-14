"""Deterministic answer checks for private, offline benchmark grading."""
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, DecimalException
from fractions import Fraction
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.answer_validation import reject_constant, unique_object

VERSION = "m05-c-v1"
Status = Literal["PASS", "FAIL", "INCONCLUSIVE"]
DIGITS = r"[0-9]+"
NUMBER = re.compile(rf"[+-]?(?:{DIGITS}/{DIGITS}|{DIGITS}(?:\.[0-9]+)?|\.[0-9]+)", re.ASCII)
NONFINITE = re.compile(r"[+-]?(?:nan|inf(?:inity)?)", re.IGNORECASE)
FENCE = re.compile(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", re.DOTALL)
LIST_ITEM = re.compile(r"^[ \t]*(?:[-*+]|[0-9]+[.)])[ \t]+\S")
JsonKind = Literal["object", "array", "string", "number", "integer", "boolean", "null"]


class Specification(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


def rational(value: str, fractions: bool) -> Fraction:
    if len(value) > 128 or NUMBER.fullmatch(value) is None or ("/" in value and not fractions):
        raise ValueError("Expected a finite integer, decimal or enabled fraction")
    try:
        return Fraction(value)
    except ZeroDivisionError as exc:
        raise ValueError("Zero denominator") from exc


class Numeric(Specification):
    kind: Literal["numeric"]
    expected: str
    fractions: bool = False
    unit: str | None = None
    extraction: Literal["whole", "final_line"] = "whole"
    prefix: str | None = None
    abs_tolerance: str = "0"
    rel_tolerance: str = "0"

    @model_validator(mode="after")
    def verify(self):
        rational(self.expected, self.fractions)
        for tolerance in (self.abs_tolerance, self.rel_tolerance):
            if rational(tolerance, self.fractions) < 0:
                raise ValueError("Tolerance cannot be negative")
        for literal in (self.prefix, self.unit):
            if literal is not None and (not literal.strip() or "\n" in literal or "\r" in literal):
                raise ValueError("Use a nonblank single-line unit or prefix")
        if self.unit is not None and self.unit != self.unit.strip():
            raise ValueError("Unit cannot have leading or trailing whitespace")
        return self


class Text(Specification):
    kind: Literal["classification", "exact_text"]
    expected: Annotated[str, Field(min_length=1)]
    alternatives: list[str] = Field(default_factory=list, max_length=64)
    ignore_case: bool = False
    normalize_whitespace: bool = False

    @model_validator(mode="after")
    def verify(self):
        values = [self.expected, *self.alternatives]
        if any(not value.strip() for value in values):
            raise ValueError("Accepted answers must be nonblank")
        if self.kind == "classification" and any(re.search(r"[,;|\r\n]", value) for value in values):
            raise ValueError("Each accepted classification label must be a single label")
        return self


def decode_json(text: str) -> object:
    return json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_constant,
                      parse_float=Decimal)


def json_type(value: object, kind: JsonKind) -> bool:
    types = {"object": (dict,), "array": (list,), "string": (str,), "number": (int, Decimal),
             "integer": (int,), "boolean": (bool,), "null": (type(None),)}
    return type(value) in types[kind]


def normalize(text: str, ignore_case: bool, whitespace: bool) -> str:
    if whitespace:
        text = " ".join(text.split())
    return text.casefold() if ignore_case else text


class JsonRule(Specification):
    type: JsonKind
    expected_json: str | None = None
    required: dict[str, "JsonRule"] = Field(default_factory=dict, max_length=128)
    items: "JsonRule | None" = None
    allow_extra: bool = True
    ignore_case: bool = False
    normalize_whitespace: bool = False

    @model_validator(mode="after")
    def verify(self):
        if self.type != "object" and (self.required or not self.allow_extra):
            raise ValueError("Property rules require object type")
        if self.items is not None and self.type != "array":
            raise ValueError("Item rules require array type")
        if (self.ignore_case or self.normalize_whitespace) and self.type != "string":
            raise ValueError("Normalization requires string type")
        if self.expected_json is not None:
            try:
                expected = decode_json(self.expected_json)
                if check_json(expected, self) is not None:
                    raise ValueError("Expected value violates its own rule")
            except (RecursionError, DecimalException) as exc:
                raise ValueError("Invalid expected JSON") from exc
        return self


class Json(Specification):
    kind: Literal["json", "extraction"]
    rule: JsonRule
    allow_fence: bool = False

    @model_validator(mode="after")
    def verify(self):
        if self.kind == "extraction" and (self.rule.type != "object" or not self.rule.required):
            raise ValueError("Extraction requires an object with named fields")
        return self


class Bounds(Specification):
    minimum: int = Field(ge=0)
    maximum: int = Field(ge=0)

    @model_validator(mode="after")
    def verify(self):
        if self.minimum > self.maximum:
            raise ValueError("Minimum exceeds maximum")
        return self


class Instructions(Specification):
    kind: Literal["instructions"]
    prefix: str | None = Field(default=None, min_length=1)
    suffix: str | None = Field(default=None, min_length=1)
    required_phrases: list[str] = Field(default_factory=list, max_length=64)
    forbidden_phrases: list[str] = Field(default_factory=list, max_length=64)
    words: Bounds | None = None
    lines: Bounds | None = None
    list_items: Bounds | None = None
    format: Literal["text", "json_only", "no_markdown_fence"] = "text"

    @field_validator("required_phrases", "forbidden_phrases")
    @classmethod
    def verify_phrases(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values):
            raise ValueError("Phrases must be nonblank")
        return values

    @model_validator(mode="after")
    def verify(self):
        if not any((
            self.prefix, self.suffix, self.required_phrases, self.forbidden_phrases,
            self.words, self.lines, self.list_items, self.format != "text",
        )):
            raise ValueError("Provide at least one instruction constraint")
        required_literals = [*self.required_phrases, self.prefix or "", self.suffix or ""]
        if any(forbidden in required for required in required_literals
               for forbidden in self.forbidden_phrases):
            raise ValueError("Required text contains a forbidden phrase")
        return self


class Manual(Specification):
    kind: Literal["manual"]
    reason: str = Field(min_length=1)


class Composite(Specification):
    kind: Literal["composite"]
    requirements: list["Checker"] = Field(min_length=1, max_length=32)


Checker = Annotated[Numeric | Text | Json | Instructions | Manual | Composite,
                    Field(discriminator="kind")]
Composite.model_rebuild()


class GradeRequest(Specification):
    prompt_id: str = Field(min_length=1)
    response: str
    checker: Checker


@dataclass(frozen=True)
class Result:
    status: Status
    code: str
    explanation: str
    checker_version: str = VERSION
    evidence: dict = field(default_factory=dict)


def outcome(status: Status, code: str, explanation: str, **evidence) -> Result:
    return Result(status, code, explanation, evidence=evidence)


def compare_numeric(response: str, spec: Numeric) -> Result:
    answer = response.strip()
    if spec.extraction == "final_line":
        answer = answer.splitlines()[-1].strip()
    if spec.prefix is not None:
        if not answer.startswith(spec.prefix):
            return outcome("FAIL", "missing_prefix", "Required answer marker was absent.")
        answer = answer[len(spec.prefix):].strip()
    if spec.unit is not None:
        suffix = " " + spec.unit
        if not answer.endswith(suffix):
            return outcome("FAIL", "unit_mismatch", "Required literal unit was absent.")
        answer = answer[:-len(suffix)].strip()
    if NONFINITE.fullmatch(answer):
        return outcome("FAIL", "non_finite", "An explicitly non-finite response is invalid.")
    if NUMBER.fullmatch(answer) is None:
        if len(NUMBER.findall(answer)) > 1:
            return outcome("INCONCLUSIVE", "ambiguous_numeric", "The extraction contains multiple numbers.")
        return outcome("FAIL", "numeric_format", "The extraction is not a single supported numeric literal.")
    try:
        actual = rational(answer, spec.fractions)
    except ValueError:
        return outcome("FAIL", "invalid_numeric", "The response number is outside the accepted syntax.")
    expected = rational(spec.expected, spec.fractions)
    difference = abs(actual - expected)
    tolerance = max(rational(spec.abs_tolerance, spec.fractions),
                    abs(expected) * rational(spec.rel_tolerance, spec.fractions))
    matches = difference <= tolerance
    return outcome("PASS" if matches else "FAIL", "numeric_match" if matches else "numeric_mismatch",
                   "Compared an explicitly extracted value against the configured tolerance.",
                   absolute_error=str(difference), tolerance=str(tolerance))


def equal_json(actual: object, expected: object) -> bool:
    if json_type(actual, "number") and json_type(expected, "number"):
        return actual == expected
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(equal_json(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(equal_json(a, b) for a, b in zip(actual, expected))
    return actual == expected


def check_json(value: object, rule: JsonRule, path: tuple[str | int, ...] = ()) -> tuple[str, tuple] | None:
    if not json_type(value, rule.type):
        return "wrong_type", path
    if rule.expected_json is not None:
        expected = decode_json(rule.expected_json)
        if isinstance(value, str):
            value = normalize(value, rule.ignore_case, rule.normalize_whitespace)
            expected = normalize(expected, rule.ignore_case, rule.normalize_whitespace)
        if not equal_json(value, expected):
            return "wrong_value", path
    if isinstance(value, dict):
        for name, child in rule.required.items():
            if name not in value:
                return "missing_property", (*path, name)
            error = check_json(value[name], child, (*path, name))
            if error is not None:
                return error
        if not rule.allow_extra and value.keys() - rule.required.keys():
            return "unexpected_property", path
    if isinstance(value, list) and rule.items is not None:
        for index, item in enumerate(value):
            error = check_json(item, rule.items, (*path, index))
            if error is not None:
                return error
    return None


def compare_json(response: str, spec: Json) -> Result:
    text = response.strip(" \r\t\n")
    wrapper = FENCE.fullmatch(text) if spec.allow_fence else None
    if wrapper is not None:
        text = wrapper[1]
    try:
        parsed = decode_json(text)
        error = check_json(parsed, spec.rule)
    except (ValueError, RecursionError, DecimalException):
        return outcome("FAIL", "invalid_json", "Expected one valid JSON value in the allowed format.")
    if error is not None:
        code, path = error
        return outcome("FAIL", code, "A JSON requirement failed at the recorded path.", path=list(path))
    return outcome("PASS", "json_match", "JSON matched the configured structure and values.")


def compare_instructions(response: str, spec: Instructions) -> Result:
    checks: dict[str, bool] = {}
    if spec.prefix is not None:
        checks["prefix"] = response.startswith(spec.prefix)
    if spec.suffix is not None:
        checks["suffix"] = response.endswith(spec.suffix)
    if spec.required_phrases:
        checks["required_phrases"] = all(phrase in response for phrase in spec.required_phrases)
    if spec.forbidden_phrases:
        checks["forbidden_phrases"] = all(phrase not in response for phrase in spec.forbidden_phrases)
    lines = response.splitlines()
    counts = {"words": len(response.split()), "lines": len(lines),
              "list_items": sum(bool(LIST_ITEM.match(line)) for line in lines)}
    for name, count in counts.items():
        bounds = getattr(spec, name)
        if bounds is not None:
            checks[name] = bounds.minimum <= count <= bounds.maximum
    if spec.format == "no_markdown_fence":
        checks["format"] = "```" not in response and "~~~" not in response
    if spec.format == "json_only":
        try:
            decode_json(response)
        except (ValueError, RecursionError, DecimalException):
            checks["format"] = False
        else:
            checks["format"] = True
    passed = all(checks.values())
    return outcome("PASS" if passed else "FAIL", "constraints_met" if passed else "constraint_failed",
                   "Checked literal formatting constraints.", checks=checks, counts=counts)


def evaluate(response: str, spec: Checker) -> Result:
    if isinstance(spec, Manual):
        return outcome("INCONCLUSIVE", "manual_review_required", "Use the team's human grading rubric.")
    if isinstance(spec, Composite):
        requirements = [evaluate(response, child) for child in spec.requirements]
        statuses = {child.status for child in requirements}
        status = "FAIL" if "FAIL" in statuses else "INCONCLUSIVE" if "INCONCLUSIVE" in statuses else "PASS"
        return outcome(status, "composite", "All mandatory requirements must pass.",
                       requirements=[{"kind": child.kind, "status": result.status, "code": result.code,
                                      "explanation": result.explanation, "checker_version": result.checker_version,
                                      "evidence": result.evidence}
                                     for child, result in zip(spec.requirements, requirements)])
    if not response.strip():
        return outcome("FAIL", "empty_response", "The completed response contained no answer.")
    if isinstance(spec, Text):
        normalized = lambda value: normalize(value, spec.ignore_case, spec.normalize_whitespace)
        matches = normalized(response) in {normalized(answer) for answer in [spec.expected, *spec.alternatives]}
        return outcome("PASS" if matches else "FAIL", "text_match" if matches else "text_mismatch",
                       "Compared the entire answer with the configured alternatives.")
    if isinstance(spec, Numeric):
        return compare_numeric(response, spec)
    if isinstance(spec, Json):
        return compare_json(response, spec)
    return compare_instructions(response, spec)


def check(request: GradeRequest) -> Result:
    return evaluate(request.response, request.checker)


def requires_manual(spec: Checker) -> bool:
    return isinstance(spec, Manual) or (
        isinstance(spec, Composite) and any(requires_manual(child) for child in spec.requirements)
    )
