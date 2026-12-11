"""Deterministic checks for explicitly declared output contracts."""
import json
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ValidationStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNVERIFIED = "UNVERIFIED"


class ExactText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["exact_text"]
    expected: str = Field(strict=True, min_length=1, max_length=8000)


    @field_validator("expected")
    @classmethod
    def reject_blank_expected(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Expected text must contain non-whitespace characters")
        return value


class JsonObject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["json_object"]
    required_keys: list[Annotated[str, Field(strict=True, min_length=1, max_length=256)]] = Field(
        default_factory=list, max_length=64
    )


AnswerContract = Annotated[ExactText | JsonObject, Field(discriminator="kind")]


class AnswerValidation(BaseModel):
    status: ValidationStatus
    rule: Literal["none", "exact_text", "json_object"]
    reason: str
    validator_version: Literal["deterministic-v1"] = "deterministic-v1"


def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def reject_constant(_: str) -> None:
    raise ValueError("Nonstandard JSON constant")


def validate_answer(answer: str, contract: AnswerContract | None) -> AnswerValidation:
    rule = contract.kind if contract is not None else "none"
    if not answer.strip():
        return AnswerValidation(status=ValidationStatus.FAIL, rule=rule, reason="empty_answer")
    if contract is None:
        return AnswerValidation(status=ValidationStatus.UNVERIFIED, rule=rule, reason="no_contract")
    if isinstance(contract, ExactText):
        matches = answer == contract.expected
        return AnswerValidation(status=ValidationStatus.PASS if matches else ValidationStatus.FAIL,
                                rule=rule, reason="exact_match" if matches else "text_mismatch")

    try:
        parsed = json.loads(answer, object_pairs_hook=unique_object, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        return AnswerValidation(status=ValidationStatus.FAIL, rule=rule, reason="invalid_json")
    if not isinstance(parsed, dict):
        return AnswerValidation(status=ValidationStatus.FAIL, rule=rule, reason="expected_object")
    if not set(contract.required_keys).issubset(parsed):
        return AnswerValidation(status=ValidationStatus.FAIL, rule=rule, reason="missing_required_keys")
    return AnswerValidation(status=ValidationStatus.PASS, rule=rule, reason="object_contract_met")
