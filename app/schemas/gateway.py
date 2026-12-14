"""Gateway HTTP contracts, importable without loading inference dependencies."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.answer_validation import AnswerContract, AnswerValidation, ValidationStatus
from app.escalation import EscalationReason
from app.schemas.prediction import ComplexityTier
from app.schemas.request import PromptRequest


class GatewayRequest(PromptRequest):
    answer_contract: AnswerContract | None = None


class EscalationDetails(BaseModel):
    enabled: bool
    performed: bool
    reason: EscalationReason
    policy_version: str
    initial_model: str
    final_model: str
    attempt_count: int
    max_attempts: int
    initial_validation_status: ValidationStatus
    final_validation_status: ValidationStatus


class GatewayResponse(BaseModel):
    request_id: UUID
    predicted_complexity: ComplexityTier
    classifier_confidence: float = Field(ge=0, le=1)
    selected_model: str
    routing_reason: str
    routing_policy_version: str
    generated_response: str
    processing_latency_ms: float = Field(ge=0, allow_inf_nan=False)
    simulated: bool
    input_tokens: int | None = None
    output_tokens: int | None = None
    model_digest: str | None = None
    inference_wall_ms: float | None = None
    total_duration_ms: float | None = None
    load_duration_ms: float | None = None
    prompt_eval_duration_ms: float | None = None
    generation_duration_ms: float | None = None
    finish_reason: str | None = None
    truncated: bool | None = None
    answer_validation: AnswerValidation
    escalation: EscalationDetails | None = None


class GatewayStatus(BaseModel):
    inference_mode: Literal["mock", "real"]
    escalation_enabled: bool
    request_timeout_seconds: float
