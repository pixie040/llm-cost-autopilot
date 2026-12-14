"""Experimental, opt-in policy for one quality-based escalation."""
from dataclasses import dataclass
from typing import Literal, Protocol

from app.answer_validation import AnswerValidation

SMALL = "qwen2.5:1.5b-instruct"
STRONG = "qwen2.5:3b-instruct"
MAX_ATTEMPTS = 2

EscalationReason = Literal[
    "disabled", "validated", "unverified", "ineligible_model",
    "ineligible_failure", "deterministic_validation_failed",
]
ELIGIBLE_FAILURES = {
    ("exact_text", "text_mismatch"),
    ("json_object", "invalid_json"),
    ("json_object", "expected_object"),
    ("json_object", "missing_required_keys"),
    ("exact_text", "empty_answer"),
    ("json_object", "empty_answer"),
}


class EscalationPolicy(Protocol):
    enabled: bool
    version: str

    def decide(self, model: str, validation: AnswerValidation) -> EscalationReason: ...


@dataclass(frozen=True)
class ExperimentalEscalationPolicy:
    enabled: bool = False
    version: str = "experimental-validation-v1"
    eligible_model: str = SMALL

    def decide(self, model: str, validation: AnswerValidation) -> EscalationReason:
        if not self.enabled:
            return "disabled"
        if validation.status == "PASS":
            return "validated"
        if validation.status == "UNVERIFIED":
            return "unverified"
        if model != self.eligible_model:
            return "ineligible_model"
        if (validation.rule, validation.reason) not in ELIGIBLE_FAILURES:
            return "ineligible_failure"
        return "deterministic_validation_failed"
