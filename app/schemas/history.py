"""Public, metadata-only history contracts."""
from datetime import datetime
from typing import Literal, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.answer_validation import ValidationStatus
from app.escalation import EscalationReason
from app.schemas.prediction import ComplexityTier

ExecutionStatus = Literal["pending", "succeeded", "failed", "interrupted"]
PublicError = Literal[
    "ClassifierError", "ValidatorError", "InferenceTimeout", "ModelUnavailable",
    "MalformedResponse", "InferenceError", "InsufficientMemory", "unknown_error",
]
PUBLIC_ERRORS = {
    "ClassifierError", "ValidatorError", "InferenceTimeout", "ModelUnavailable",
    "MalformedResponse", "InferenceError", "InsufficientMemory",
}


PUBLIC_ROUTING_REASONS = {
    "Experimental, unvalidated policy. Simple complexity selects the smaller candidate.",
    "Experimental, unvalidated policy. Complex complexity selects the stronger candidate.",
    "Experimental, unvalidated policy. Medium complexity uses the configured small candidate.",
    "Experimental, unvalidated policy. Medium complexity uses the configured strong candidate.",
}
PUBLIC_VALIDATION_REASONS = {
    "empty_answer", "no_contract", "exact_match", "text_mismatch", "invalid_json",
    "expected_object", "missing_required_keys", "object_contract_met",
}


class HistoryPageQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=10_000)


class HistoryQuery(HistoryPageQuery):
    status: ExecutionStatus | None = None
    model: str | None = Field(default=None, min_length=1, max_length=256,
                              description="Exact tag of the recorded final response model")
    predicted_complexity: ComplexityTier | None = None
    simulated: bool | None = None
    validation_status: ValidationStatus | None = None
    escalation_performed: bool | None = None


class RequestSummary(BaseModel):
    request_id: UUID
    created_at: datetime
    completed_at: datetime | None
    status: ExecutionStatus
    predicted_complexity: ComplexityTier | None
    complexity_confidence: float | None
    initial_model: str | None
    final_model: str | None
    final_validation_status: ValidationStatus | None
    escalation_performed: bool | None
    attempt_count: int
    simulated: bool
    total_latency_ms: float | None


class RequestDetail(RequestSummary):
    classifier_version: str | None
    routing_reason: str | None
    routing_policy_version: str | None
    escalation_reason: str | None
    escalation_policy_version: str | None
    final_attempt_id: int | None
    final_attempt_latency_ms: float | None
    final_prompt_tokens: int | None
    final_completion_tokens: int | None
    error_type: PublicError | None

    @field_validator("escalation_reason")
    @classmethod
    def sanitize_escalation_reason(cls, value: str | None) -> str | None:
        return value if value in get_args(EscalationReason) else None

    @field_validator("routing_reason")
    @classmethod
    def sanitize_routing_reason(cls, value: str | None) -> str | None:
        return value if value in PUBLIC_ROUTING_REASONS else None

    @field_validator("error_type", mode="before")
    @classmethod
    def sanitize_error(cls, value: str | None) -> str | None:
        return value if value is None or value in PUBLIC_ERRORS else "unknown_error"


class AttemptSummary(BaseModel):
    attempt_id: int
    attempt_number: int
    model_name: str
    started_at: datetime
    completed_at: datetime | None
    status: ExecutionStatus
    simulated: bool
    latency_ms: float | None
    load_duration_ms: float | None
    model_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    total_duration_ms: float | None = None
    prompt_eval_duration_ms: float | None = None
    generation_duration_ms: float | None = None
    prompt_tokens: int | None
    completion_tokens: int | None
    finish_reason: str | None
    truncated: bool | None
    validation_status: ValidationStatus | None
    validation_rule: str | None
    validation_reason: str | None
    validator_version: str | None
    error_type: PublicError | None

    @field_validator("validation_rule")
    @classmethod
    def sanitize_validation_rule(cls, value: str | None) -> str | None:
        return value if value in {"none", "exact_text", "json_object"} else None

    @field_validator("validation_reason")
    @classmethod
    def sanitize_validation_reason(cls, value: str | None) -> str | None:
        return value if value in PUBLIC_VALIDATION_REASONS else None

    @field_validator("finish_reason")
    @classmethod
    def sanitize_finish_reason(cls, value: str | None) -> str | None:
        return value if value in {"stop", "length", "load", "unload"} else None

    @field_validator("error_type", mode="before")
    @classmethod
    def sanitize_error(cls, value: str | None) -> str | None:
        return value if value is None or value in PUBLIC_ERRORS else "unknown_error"


class RequestPage(BaseModel):
    items: list[RequestSummary]
    limit: int
    offset: int
    next_offset: int | None


class AttemptPage(BaseModel):
    request_id: UUID
    items: list[AttemptSummary]
    limit: int
    offset: int
    next_offset: int | None
